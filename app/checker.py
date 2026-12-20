import asyncio
import logging
import time

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.checkers.dns import check_dns
from app.checkers.http import check_http
from app.checkers.ssl import check_ssl
from app.checkers.tcp import check_tcp
from app.config import get_settings
from app.incidents import process_result
from app.metrics import record_check, record_ssl_days
from app.models import CheckResult, Monitor
from app.notifiers.base import notify_ssl_expiring
from app.security import guard_monitor_target, parse_host_port

logger = logging.getLogger(__name__)


async def run_check(db: Session, monitor: Monitor) -> CheckResult:
    started = time.perf_counter()
    status_code = None
    error = None
    is_up = False
    ssl_days_remaining = None
    try:
        await asyncio.to_thread(
            guard_monitor_target,
            monitor.type,
            monitor.target,
            get_settings().allow_private_targets,
        )
        if monitor.type == "http":
            is_up, status_code, error, ssl_days_remaining = await check_http(
                monitor.target,
                monitor.timeout_seconds,
                monitor.expected_status,
                monitor.expected_keyword,
            )
        elif monitor.type == "tcp":
            host, port = parse_host_port(monitor.target, 0, require_port=True)
            is_up, status_code, error = await check_tcp(host, port, monitor.timeout_seconds)
        elif monitor.type == "dns":
            is_up, status_code, error = await check_dns(
                monitor.target, monitor.expected_value, monitor.timeout_seconds
            )
        elif monitor.type == "ssl":
            host, port = parse_host_port(monitor.target, 443)
            is_up, status_code, error, ssl_days_remaining = await check_ssl(
                host, port, monitor.timeout_seconds
            )
        else:
            error = f"Unsupported monitor type: {monitor.type}"
    except HTTPException as exc:
        error = str(exc.detail)
    except (httpx.TimeoutException, asyncio.TimeoutError):
        error = "Check timed out"
    except httpx.HTTPError as exc:
        error = f"HTTP request failed: {type(exc).__name__}"
    except (OSError, ValueError) as exc:
        error = f"Check failed: {type(exc).__name__}"

    duration_ms = (time.perf_counter() - started) * 1000
    result = CheckResult(
        monitor_id=monitor.id,
        is_up=is_up,
        status_code=status_code,
        response_time_ms=duration_ms,
        error_message=error,
        ssl_days_remaining=ssl_days_remaining,
    )
    db.add(result)
    db.commit()
    db.refresh(result)
    record_check(monitor.id, is_up, duration_ms)
    if ssl_days_remaining is not None:
        record_ssl_days(monitor.id, ssl_days_remaining)
        if ssl_days_remaining >= 14:
            monitor.ssl_warning_sent = False
            db.commit()
        elif not monitor.ssl_warning_sent:
            try:
                monitor.ssl_warning_sent = await notify_ssl_expiring(monitor, ssl_days_remaining)
                db.commit()
            except Exception:
                logger.warning("TLS expiry notification failed", extra={"monitor_id": monitor.id})
    try:
        await process_result(db, monitor, result)
    except Exception:
        logger.exception("Incident processing failed", extra={"monitor_id": monitor.id})
    return result
