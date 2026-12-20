import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.checker import run_check
from app.config import get_settings
from app.db import get_db
from app.models import CheckResult, Monitor
from app.scheduler import start_scheduler, stop_scheduler, sync_jobs
from app.schemas import MonitorCreate, MonitorPatch, MonitorRead
from app.security import assert_public_http_target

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
        cards.append(
            {
                "name": monitor.name,
                "status": state,
                "color": state_color,
                "uptime": uptime_values,
                "history": [row.is_up for row in reversed(results[:48])],
            }
        )
    return TEMPLATES.TemplateResponse(
        request=request,
        name="status.html",
        context={"request": request, "title": get_settings().site_title, "monitors": cards},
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
    assert_public_http_target(payload.target, settings.allow_private_targets, allow_unresolved=True)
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
    if "target" in values:
        assert_public_http_target(
            values["target"], get_settings().allow_private_targets, allow_unresolved=True
        )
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
