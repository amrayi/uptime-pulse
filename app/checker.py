import asyncio
import time

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.incidents import process_result
from app.metrics import record_check
from app.models import CheckResult, Monitor
from app.security import assert_public_http_target


async def run_check(db: Session, monitor: Monitor) -> CheckResult:
    started = time.perf_counter()
    status_code = None
    error = None
    is_up = False
    try:
        await asyncio.to_thread(
            assert_public_http_target, monitor.target, get_settings().allow_private_targets
        )
        async with httpx.AsyncClient(
            timeout=monitor.timeout_seconds, follow_redirects=False
        ) as client:
            response = await client.get(monitor.target)
        status_code = response.status_code
        is_up = status_code == monitor.expected_status
        if monitor.expected_keyword and monitor.expected_keyword not in response.text:
            is_up = False
            error = "Expected keyword was not found"
        elif not is_up:
            error = f"Unexpected HTTP status: {status_code}"
    except HTTPException as exc:
        error = str(exc.detail)
    except httpx.TimeoutException:
        error = "Request timed out"
    except httpx.HTTPError as exc:
        error = f"HTTP request failed: {type(exc).__name__}"
    result = CheckResult(
        monitor_id=monitor.id,
        is_up=is_up,
        status_code=status_code,
        response_time_ms=(time.perf_counter() - started) * 1000,
        error_message=error,
    )
    db.add(result)
    db.commit()
    db.refresh(result)
    record_check(monitor.id, is_up, result.response_time_ms or 0)
    try:
        await process_result(db, monitor, result)
    except Exception:
        import logging

        logging.getLogger(__name__).exception(
            "Incident processing failed", extra={"monitor_id": monitor.id}
        )
    return result
