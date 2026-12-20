import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import CheckResult, Incident, Monitor
from app.notifiers.base import notify

logger = logging.getLogger(__name__)


async def process_result(db: Session, monitor: Monitor, result: CheckResult) -> None:
    incident = db.scalar(
        select(Incident)
        .where(Incident.monitor_id == monitor.id, Incident.status == "open")
        .order_by(Incident.started_at.desc())
        .limit(1)
    )
    if result.is_up:
        if incident is None:
            return
        incident.status = "resolved"
        incident.resolved_at = datetime.now(timezone.utc)
        db.commit()
        try:
            await notify(monitor, incident, recovered=True)
        except Exception:
            logger.exception("Recovery notification failed", extra={"monitor_id": monitor.id})
        incident.notified_up = True
        db.commit()
        return

    incident = incident or _open_incident_after_threshold(db, monitor, result)
    if incident is None:
        return
    incident.last_error = result.error_message
    db.commit()
    if incident.notified_down:
        return
    try:
        await notify(monitor, incident, recovered=False)
    except Exception:
        logger.exception("Down notification failed", extra={"monitor_id": monitor.id})
    incident.notified_down = True
    db.commit()


def _open_incident_after_threshold(
    db: Session, monitor: Monitor, result: CheckResult
) -> Incident | None:
    recent = db.scalars(
        select(CheckResult)
        .where(CheckResult.monitor_id == monitor.id)
        .order_by(CheckResult.checked_at.desc())
        .limit(get_settings().failure_threshold)
    ).all()
    threshold = get_settings().failure_threshold
    if len(recent) < threshold or any(row.is_up for row in recent):
        return None
    incident = Incident(
        monitor_id=monitor.id,
        status="open",
        started_at=recent[-1].checked_at,
        last_error=result.error_message,
    )
    db.add(incident)
    db.commit()
    db.refresh(incident)
    return incident
