import logging
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.checker import run_check
from app.config import get_settings
from app.db import get_db
from app.metrics import HTTP_REQUEST_DURATION, HTTP_REQUESTS_TOTAL, metrics_payload
from app.models import CheckResult, Incident, Monitor
from app.notifiers.base import test_notifications
from app.scheduler import start_scheduler, stop_scheduler, sync_jobs
from app.schemas import MonitorCreate, MonitorPatch, MonitorRead, validate_target_for_type
from app.security import guard_monitor_target

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
logger = logging.getLogger("uptime_pulse")
APP_DIR = Path(__file__).parent
TEMPLATES = Jinja2Templates(directory=APP_DIR / "templates")


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    if not settings.admin_token:
        raise RuntimeError("ADMIN_TOKEN must be configured")
    if settings.database_url.startswith("sqlite"):
        Path("data").mkdir(exist_ok=True)
    command.upgrade(Config(str(APP_DIR.parent / "alembic.ini")), "head")
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(title=get_settings().site_title, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")


@app.middleware("http")
async def collect_api_metrics(request: Request, call_next):
    started = datetime.now(timezone.utc)
    response = await call_next(request)
    route = request.scope.get("route")
    path = route.path if route else "unmatched"
    method = request.method
    HTTP_REQUESTS_TOTAL.labels(method=method, path=path, status=str(response.status_code)).inc()
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    HTTP_REQUEST_DURATION.labels(method=method, path=path).observe(elapsed)
    return response


@app.get("/metrics")
def metrics(request: Request):
    token = get_settings().metrics_token
    if token:
        authorization = request.headers.get("Authorization", "")
        supplied = authorization.removeprefix("Bearer ")
        if not authorization.startswith("Bearer ") or not secrets.compare_digest(supplied, token):
            raise HTTPException(status_code=401, detail="Invalid metrics token")
    payload, content_type = metrics_payload()
    return Response(content=payload, media_type=content_type)


@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as exc:
        logger.exception("Database health check failed")
        raise HTTPException(status_code=503, detail="database unavailable") from exc


@app.get("/api/status")
def public_status(db: Session = Depends(get_db)):
    monitors = db.scalars(select(Monitor).where(Monitor.is_public.is_(True))).all()
    status = []
    for monitor in monitors:
        latest = db.scalar(
            select(CheckResult)
            .where(CheckResult.monitor_id == monitor.id)
            .order_by(CheckResult.checked_at.desc())
            .limit(1)
        )
        status.append(
            {
                "id": monitor.id,
                "name": monitor.name,
                "is_up": latest.is_up if latest else None,
                "last_checked_at": latest.checked_at if latest else None,
            }
        )
    return status


@app.get("/badge/{monitor_id}.svg")
def uptime_badge(
    monitor_id: int,
    period: str = Query(default="24h", pattern="^(24h|7d|30d)$"),
    db: Session = Depends(get_db),
):
    monitor = db.get(Monitor, monitor_id)
    if not monitor or not monitor.is_public:
        raise HTTPException(status_code=404, detail="Public monitor not found")
    days = {"24h": 1, "7d": 7, "30d": 30}[period]
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.scalars(
        select(CheckResult).where(
            CheckResult.monitor_id == monitor_id,
            CheckResult.checked_at >= cutoff,
        )
    ).all()
    value = f"{sum(row.is_up for row in rows) / len(rows) * 100:.2f}%" if rows else "no data"
    percent = sum(row.is_up for row in rows) / len(rows) * 100 if rows else None
    color = (
        "#16a34a"
        if percent is not None and percent >= 99.5
        else "#eab308"
        if percent is not None and percent >= 95
        else "#dc2626"
        if percent is not None
        else "#64748b"
    )
    label = xml_escape(f"{monitor.name} uptime", {'"': "&quot;", "'": "&apos;"})
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="220" height="20" role="img" '
        f'aria-label="{label}: {xml_escape(value)}">'
        '<defs><linearGradient id="g"><stop offset="0" stop-color="#555"/>'
        '<stop offset="1" stop-color="#333"/></linearGradient></defs>'
        '<rect width="220" height="20" rx="3" fill="url(#g)"/>'
        f'<rect x="132" width="88" height="20" rx="3" fill="{color}"/>'
        f'<text x="66" y="14" fill="#fff" text-anchor="middle" font-size="11">{label}</text>'
        '<text x="176" y="14" fill="#fff" text-anchor="middle" font-size="11">'
        f"{xml_escape(value)}</text>"
        "</svg>"
    )
    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=60"},
    )


@app.get("/", response_class=HTMLResponse)
def status_page(request: Request, db: Session = Depends(get_db)):
    monitors = db.scalars(select(Monitor).where(Monitor.is_public.is_(True))).all()
    cards = []
    now = datetime.now(timezone.utc)
    for monitor in monitors:
        results = db.scalars(
            select(CheckResult)
            .where(
                CheckResult.monitor_id == monitor.id,
                CheckResult.checked_at >= now - timedelta(days=30),
            )
            .order_by(CheckResult.checked_at.desc())
            .limit(5000)
        ).all()
        latest = results[0] if results else None
        state = "Operational" if latest and latest.is_up else "Down" if latest else "Pending"
        state_color = (
            "#16a34a" if state == "Operational" else "#dc2626" if state == "Down" else "#64748b"
        )
        uptime_values = []
        for days in (1, 7, 30):
            cutoff = now - timedelta(days=days)
            matching = []
            for result in results:
                checked_at = result.checked_at
                checked_at = (
                    checked_at.replace(tzinfo=timezone.utc)
                    if checked_at.tzinfo is None
                    else checked_at
                )
                if checked_at >= cutoff:
                    matching.append(result)
            ratio = sum(row.is_up for row in matching) / len(matching) * 100 if matching else None
            uptime_values.append(f"{ratio:.2f}%" if ratio is not None else "No data")
        recent = list(reversed(results[:48]))
        max_response = max((row.response_time_ms or 0 for row in recent), default=0) or 1
        response_points = [
            f"{index * 12.5:.1f},{90 - (row.response_time_ms or 0) / max_response * 80:.1f}"
            for index, row in enumerate(recent)
        ]
        cards.append(
            {
                "name": monitor.name,
                "status": state,
                "color": state_color,
                "uptime": uptime_values,
                "history": [row.is_up for row in recent],
                "response_points": " ".join(response_points),
            }
        )
    return TEMPLATES.TemplateResponse(
        request=request,
        name="status.html",
        context={"request": request, "title": get_settings().site_title, "monitors": cards},
    )


@app.get("/incidents", response_class=HTMLResponse)
def incident_history(request: Request, db: Session = Depends(get_db)):
    rows = db.execute(
        select(Incident, Monitor.name)
        .join(Monitor)
        .where(Monitor.is_public.is_(True))
        .order_by(Incident.started_at.desc())
        .limit(100)
    ).all()
    incidents = [
        {
            "monitor_name": name,
            "status": incident.status,
            "started_at": incident.started_at,
            "resolved_at": incident.resolved_at,
            "last_error": incident.last_error,
        }
        for incident, name in rows
    ]
    return TEMPLATES.TemplateResponse(
        request=request,
        name="incidents.html",
        context={"request": request, "title": get_settings().site_title, "incidents": incidents},
    )


@app.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request):
    return TEMPLATES.TemplateResponse(
        request=request, name="admin.html", context={"request": request}
    )


@app.post(
    "/api/monitors",
    response_model=MonitorRead,
    dependencies=[Depends(require_admin)],
    status_code=201,
)
def create_monitor(payload: MonitorCreate, db: Session = Depends(get_db)):
    settings = get_settings()
    interval = payload.interval_seconds or settings.default_interval
    if interval < settings.min_interval:
        raise HTTPException(
            status_code=422, detail=f"interval_seconds must be at least {settings.min_interval}"
        )
    count = db.scalar(select(func.count()).select_from(Monitor)) or 0
    if count >= settings.max_monitors:
        raise HTTPException(status_code=422, detail="Monitor limit reached")
    guard_monitor_target(
        payload.type, payload.target, settings.allow_private_targets, allow_unresolved=True
    )
    monitor_data = payload.model_dump()
    monitor_data["interval_seconds"] = interval
    monitor = Monitor(**monitor_data)
    db.add(monitor)
    db.commit()
    db.refresh(monitor)
    sync_jobs()
    return monitor


@app.get("/api/monitors", response_model=list[MonitorRead], dependencies=[Depends(require_admin)])
def list_monitors(db: Session = Depends(get_db)):
    return db.scalars(select(Monitor).order_by(Monitor.id)).all()


@app.get(
    "/api/monitors/{monitor_id}", response_model=MonitorRead, dependencies=[Depends(require_admin)]
)
def get_monitor(monitor_id: int, db: Session = Depends(get_db)):
    monitor = db.get(Monitor, monitor_id)
    if not monitor:
        raise HTTPException(status_code=404, detail="Monitor not found")
    return monitor


@app.patch(
    "/api/monitors/{monitor_id}", response_model=MonitorRead, dependencies=[Depends(require_admin)]
)
def update_monitor(monitor_id: int, payload: MonitorPatch, db: Session = Depends(get_db)):
    monitor = db.get(Monitor, monitor_id)
    if not monitor:
        raise HTTPException(status_code=404, detail="Monitor not found")
    values = payload.model_dump(exclude_unset=True)
    if values.get("interval_seconds", monitor.interval_seconds) < get_settings().min_interval:
        raise HTTPException(status_code=422, detail="interval below configured minimum")
    monitor_type = values.get("type", monitor.type)
    target = values.get("target", monitor.target)
    if "target" in values or "type" in values:
        try:
            target = validate_target_for_type(monitor_type, target)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        guard_monitor_target(
            monitor_type,
            target,
            get_settings().allow_private_targets,
            allow_unresolved=True,
        )
        values["target"] = target
    for key, value in values.items():
        setattr(monitor, key, value)
    db.commit()
    db.refresh(monitor)
    sync_jobs()
    return monitor


@app.delete("/api/monitors/{monitor_id}", dependencies=[Depends(require_admin)], status_code=204)
def delete_monitor(monitor_id: int, db: Session = Depends(get_db)):
    monitor = db.get(Monitor, monitor_id)
    if not monitor:
        raise HTTPException(status_code=404, detail="Monitor not found")
    db.delete(monitor)
    db.commit()
    sync_jobs()


@app.post("/api/monitors/{monitor_id}/check", dependencies=[Depends(require_admin)])
async def check_now(monitor_id: int, db: Session = Depends(get_db)):
    monitor = db.get(Monitor, monitor_id)
    if not monitor:
        raise HTTPException(status_code=404, detail="Monitor not found")
    return await run_check(db, monitor)


@app.get("/api/incidents", dependencies=[Depends(require_admin)])
def list_incidents(
    status: str | None = Query(default=None, pattern="^(open|resolved)$"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = select(Incident, Monitor.name).join(Monitor).order_by(Incident.started_at.desc())
    if status:
        query = query.where(Incident.status == status)
    rows = db.execute(query.limit(limit)).all()
    return [
        {
            "id": incident.id,
            "monitor_id": incident.monitor_id,
            "monitor_name": name,
            "started_at": incident.started_at,
            "resolved_at": incident.resolved_at,
            "status": incident.status,
            "last_error": incident.last_error,
            "notified_down": incident.notified_down,
            "notified_up": incident.notified_up,
        }
        for incident, name in rows
    ]


@app.post("/api/notifications/test", dependencies=[Depends(require_admin)])
async def send_test_notification():
    results = await test_notifications()
    return {"configured": bool(results), "results": results}


@app.get("/api/monitors/{monitor_id}/results", dependencies=[Depends(require_admin)])
def monitor_results(
    monitor_id: int,
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    if not db.get(Monitor, monitor_id):
        raise HTTPException(status_code=404, detail="Monitor not found")
    try:
        start = datetime.fromisoformat(from_.replace("Z", "+00:00")) if from_ else None
        end = datetime.fromisoformat(to.replace("Z", "+00:00")) if to else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="from/to must be ISO-8601 datetimes") from exc
    query = select(CheckResult).where(CheckResult.monitor_id == monitor_id)
    if start:
        query = query.where(CheckResult.checked_at >= start)
    if end:
        query = query.where(CheckResult.checked_at <= end)
    return db.scalars(query.order_by(CheckResult.checked_at.desc()).limit(limit)).all()
