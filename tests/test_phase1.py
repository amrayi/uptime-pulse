import pytest
import respx
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import delete

from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import CheckResult, Incident, Monitor
from app.scheduler import scheduler, sync_jobs


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        Base.metadata.create_all(engine)
        yield test_client


@pytest.fixture(autouse=True)
def clear_rows(client):
    db = SessionLocal()
    db.execute(delete(CheckResult))
    db.execute(delete(Incident))
    db.execute(delete(Monitor))
    db.commit()
    db.close()
    sync_jobs()


def auth():
    return {"Authorization": "Bearer test-token"}


def test_health_checks_database(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_admin_auth_required(client):
    assert client.get("/api/monitors").status_code == 401
    assert client.get("/api/monitors", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_monitor_create_list_and_private_ssrf_guard(client):
    body = {"name": "Demo", "target": "https://example.com", "interval_seconds": 30}
    response = client.post("/api/monitors", json=body, headers=auth())
    assert response.status_code == 201, response.text
    assert response.json()["name"] == "Demo"
    assert client.get("/api/monitors", headers=auth()).json()[0]["name"] == "Demo"
    private = client.post(
        "/api/monitors", json={**body, "target": "http://127.0.0.1"}, headers=auth()
    )
    assert private.status_code == 422


def test_rejects_too_short_interval(client):
    response = client.post(
        "/api/monitors",
        json={"name": "x", "target": "https://example.com", "interval_seconds": 1},
        headers=auth(),
    )
    assert response.status_code == 422


@pytest.mark.asyncio
@respx.mock
async def test_manual_http_check_records_success(client):
    respx.get("https://example.com/").mock(return_value=Response(200, text="healthy"))
    response = client.post(
        "/api/monitors",
        json={"name": "Demo", "target": "https://example.com", "interval_seconds": 30},
        headers=auth(),
    )
    monitor_id = response.json()["id"]
    checked = client.post(f"/api/monitors/{monitor_id}/check", headers=auth())
    assert checked.status_code == 200, checked.text
    assert checked.json()["is_up"] is True


def test_crud_updates_and_removes_scheduler_job(client):
    body = {"name": "Editable", "target": "https://example.com", "interval_seconds": 30}
    created = client.post("/api/monitors", json=body, headers=auth()).json()
    monitor_id = created["id"]
    assert scheduler.get_job(f"monitor:{monitor_id}") is not None
    updated = client.patch(f"/api/monitors/{monitor_id}", json={"name": "Renamed"}, headers=auth())
    assert updated.status_code == 200
    assert updated.json()["name"] == "Renamed"
    deleted = client.delete(f"/api/monitors/{monitor_id}", headers=auth())
    assert deleted.status_code == 204
    assert scheduler.get_job(f"monitor:{monitor_id}") is None


def test_unresolvable_domain_can_be_added_for_failed_check(client):
    response = client.post(
        "/api/monitors",
        json={
            "name": "Bad DNS",
            "target": "https://not-a-real-host.invalid",
            "interval_seconds": 30,
        },
        headers=auth(),
    )
    assert response.status_code == 201, response.text


def test_public_status_and_html_escape(client):
    response = client.post(
        "/api/monitors",
        json={
            "name": "<script>bad</script>",
            "target": "https://example.com",
            "interval_seconds": 30,
        },
        headers=auth(),
    )
    assert response.status_code == 201
    page = client.get("/").text
    assert "&lt;script&gt;" in page
    assert "<script>bad</script>" not in page
    assert "24h No data" in page
    assert client.get("/admin").status_code == 200
    assert client.get("/static/admin.js").status_code == 200
