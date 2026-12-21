import pytest
import respx
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import delete

from app.auth import _REQUESTS
from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import CheckResult, Incident, Monitor
from app.notifiers.base import (
    notify_ssl_expiring,
)
from app.notifiers.base import (
    test_notifications as run_test_notifications,
)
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


@pytest.mark.asyncio
@respx.mock
async def test_incident_opens_after_threshold_and_recovers_once(client):
    route = respx.get("https://example.com/").mock(
        side_effect=[Response(503), Response(500), Response(200)]
    )
    created = client.post(
        "/api/monitors",
        json={"name": "Incident monitor", "target": "https://example.com", "interval_seconds": 30},
        headers=auth(),
    ).json()
    monitor_id = created["id"]
    client.post(f"/api/monitors/{monitor_id}/check", headers=auth())
    first = client.get("/api/incidents", headers=auth()).json()
    assert first == []
    client.post(f"/api/monitors/{monitor_id}/check", headers=auth())
    opened = client.get("/api/incidents", headers=auth()).json()
    assert len(opened) == 1 and opened[0]["status"] == "open"
    client.post(f"/api/monitors/{monitor_id}/check", headers=auth())
    resolved = client.get("/api/incidents", headers=auth()).json()
    assert len(resolved) == 1 and resolved[0]["status"] == "resolved"
    assert route.call_count == 3


def test_admin_rate_limit(client):
    _REQUESTS.clear()
    try:
        for _ in range(60):
            response = client.get("/api/monitors", headers={"Authorization": "Bearer invalid"})
            assert response.status_code == 401
        blocked = client.get("/api/monitors", headers={"Authorization": "Bearer invalid"})
        assert blocked.status_code == 429
    finally:
        _REQUESTS.clear()


@pytest.mark.asyncio
@respx.mock
async def test_configured_discord_notification(monkeypatch):
    from app.config import Settings

    settings = Settings(
        admin_token="test-token", discord_webhook_url="https://discord.example/webhook"
    )
    monkeypatch.setattr("app.notifiers.base.get_settings", lambda: settings)
    route = respx.post("https://discord.example/webhook").mock(return_value=Response(204))
    result = await run_test_notifications()
    assert result == {"discord": True}
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_ssl_expiry_warning_notifies_discord(monkeypatch):
    from app.config import Settings
    from app.models import Monitor

    settings = Settings(
        admin_token="test-token", discord_webhook_url="https://discord.example/webhook"
    )
    monkeypatch.setattr("app.notifiers.base.get_settings", lambda: settings)
    route = respx.post("https://discord.example/webhook").mock(return_value=Response(204))
    monitor = Monitor(id=7, name="TLS", target="tls.example")
    sent = await notify_ssl_expiring(monitor, 8)
    assert sent is True
    assert route.call_count == 1
    assert b"expires in 8 days" in route.calls[0].request.content


def test_notification_test_endpoint(client):
    response = client.post("/api/notifications/test", headers=auth())
    assert response.status_code == 200
    assert response.json()["configured"] is False


def test_metrics_endpoint_can_require_bearer_token(client, monkeypatch):
    from app.config import Settings

    settings = Settings(admin_token="test-token", metrics_token="metrics-secret")
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    protected = client.get("/metrics", headers={"Authorization": "Bearer metrics-secret"})
    assert protected.status_code == 200
    assert "uptime_monitor_up" in protected.text


def test_metrics_endpoint_exposes_prometheus_metrics(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "uptime_http_requests_total" in response.text
    assert "uptime_scheduler_jobs" in response.text


@pytest.mark.parametrize(
    ("monitor_type", "target", "checker_name", "mock_result"),
    [
        ("tcp", "unresolved.invalid:443", "check_tcp", (True, None, None)),
        ("dns", "unresolved.invalid", "check_dns", (True, None, None)),
        ("ssl", "unresolved.invalid:443", "check_ssl", (True, None, None, 40)),
    ],
)
@pytest.mark.asyncio
async def test_non_http_checker_dispatch(
    client, monkeypatch, monitor_type, target, checker_name, mock_result
):
    import app.checker as checker

    monkeypatch.setattr(checker, "guard_monitor_target", lambda *args, **kwargs: None)

    async def fake_check(*args, **kwargs):
        return mock_result

    monkeypatch.setattr(checker, checker_name, fake_check)
    created = client.post(
        "/api/monitors",
        json={"name": monitor_type, "type": monitor_type, "target": target, "interval_seconds": 30},
        headers=auth(),
    )
    assert created.status_code == 201, created.text
    monitor_id = created.json()["id"]
    checked = client.post(f"/api/monitors/{monitor_id}/check", headers=auth())
    assert checked.status_code == 200, checked.text
    assert checked.json()["is_up"] is True
    if monitor_type == "ssl":
        assert checked.json()["ssl_days_remaining"] == 40


@pytest.mark.asyncio
async def test_dns_checker_resolves_and_validates_expected_value(monkeypatch):
    from app.checkers.dns import check_dns

    async def fake_resolve(self, target, record_type, raise_on_no_answer=False):
        if record_type == "A":
            return ["203.0.113.20"]
        return []

    monkeypatch.setattr("dns.asyncresolver.Resolver.resolve", fake_resolve)
    up, status, error = await check_dns("service.example", "203.0.113.20", timeout=1)
    assert (up, status, error) == (True, None, None)
    down, _, error = await check_dns("service.example", "203.0.113.21", timeout=1)
    assert not down and error == "Expected DNS value was not found"


def test_svg_badge_is_cached_and_period_validated(client):
    created = client.post(
        "/api/monitors",
        json={"name": "Badge", "target": "https://example.com", "interval_seconds": 30},
        headers=auth(),
    ).json()
    badge = client.get(f"/badge/{created['id']}.svg?period=7d")
    assert badge.status_code == 200
    assert "image/svg+xml" in badge.headers["content-type"]
    assert badge.headers["cache-control"] == "public, max-age=60"
    assert "no data" in badge.text
    assert client.get(f"/badge/{created['id']}.svg?period=90d").status_code == 422


@pytest.mark.asyncio
async def test_ssl_checker_reports_certificate_expiry(monkeypatch):
    import app.checkers.ssl as ssl_checker

    class TLSObject:
        def getpeercert(self):
            return {"notAfter": "Jan 01 00:00:00 2030 GMT"}

    class FakeWriter:
        def get_extra_info(self, name):
            return TLSObject()

        def close(self):
            pass

        async def wait_closed(self):
            pass

    async def fake_open_connection(*args, **kwargs):
        return None, FakeWriter()

    monkeypatch.setattr(ssl_checker.asyncio, "open_connection", fake_open_connection)
    is_up, status, error, days = await ssl_checker.check_ssl("example.com", 443, 1)
    assert is_up and status is None and error is None and days > 14


def test_private_tcp_and_dns_targets_are_blocked(client):
    tcp = client.post(
        "/api/monitors",
        json={"name": "local tcp", "type": "tcp", "target": "127.0.0.1:80"},
        headers=auth(),
    )
    dns = client.post(
        "/api/monitors",
        json={"name": "local dns", "type": "dns", "target": "localhost"},
        headers=auth(),
    )
    assert tcp.status_code == 422
    assert dns.status_code == 422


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
