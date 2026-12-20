import logging
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import delete, select

from app.checker import run_check
from app.config import get_settings
from app.db import SessionLocal
from app.metrics import SCHEDULER_JOBS
from app.models import CheckResult, Monitor

logger = logging.getLogger(__name__)
scheduler = AsyncIOScheduler(timezone="UTC")


async def check_monitor(monitor_id: int) -> None:
    db = SessionLocal()
    try:
        monitor = db.get(Monitor, monitor_id)
        if monitor and monitor.is_active:
            await run_check(db, monitor)
    except Exception:
        logger.exception("Scheduled check failed", extra={"monitor_id": monitor_id})
    finally:
        db.close()


def sync_jobs() -> None:
    db = SessionLocal()
    try:
        active = db.scalars(select(Monitor).where(Monitor.is_active.is_(True))).all()
        valid_ids = {m.id for m in active}
        for job in scheduler.get_jobs():
            if job.id.startswith("monitor:") and int(job.id.split(":")[1]) not in valid_ids:
                scheduler.remove_job(job.id)
        for monitor in active:
            scheduler.add_job(
                check_monitor,
                "interval",
                seconds=monitor.interval_seconds,
                args=[monitor.id],
                id=f"monitor:{monitor.id}",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=30,
            )
        SCHEDULER_JOBS.set(len(scheduler.get_jobs()))
    finally:
        db.close()


async def cleanup_results() -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(days=get_settings().retention_days)
    db = SessionLocal()
    try:
        db.execute(delete(CheckResult).where(CheckResult.checked_at < cutoff))
        db.commit()
    finally:
        db.close()


def start_scheduler() -> None:
    if scheduler._eventloop is not None and scheduler._eventloop.is_closed():
        scheduler._eventloop = None
    scheduler.add_job(
        cleanup_results, "cron", hour=3, id="retention", replace_existing=True, max_instances=1
    )
    sync_jobs()
    scheduler.start()


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
