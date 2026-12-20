import asyncio
import logging

import httpx

from app.config import get_settings
from app.models import Incident, Monitor

logger = logging.getLogger(__name__)


def _notification_state(incident: Incident, recovered: bool) -> str:
    if recovered:
        return "recovered"
    if incident.status == "ssl_expiring":
        return incident.last_error or "SSL certificate expiring soon"
    return "DOWN"


class Notifier:
    name = "base"

    async def send(self, monitor: Monitor, incident: Incident, recovered: bool) -> None:
        raise NotImplementedError

    async def send_with_retry(self, monitor: Monitor, incident: Incident, recovered: bool) -> bool:
        for attempt in range(3):
            try:
                await self.send(monitor, incident, recovered)
                return True
            except Exception:
                logger.warning(
                    "Notification delivery failed",
                    extra={"channel": self.name, "monitor_id": monitor.id, "attempt": attempt + 1},
                )
                if attempt < 2:
                    await asyncio.sleep(0.25 * (2**attempt))
        return False


class JsonHttpNotifier(Notifier):
    endpoint = ""

    async def post(self, payload: dict) -> None:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.post(self.endpoint, json=payload)
            response.raise_for_status()


class TelegramNotifier(JsonHttpNotifier):
    name = "telegram"

    def __init__(self, token: str, chat_id: str):
        self.endpoint = f"https://api.telegram.org/bot{token}/sendMessage"
        self.chat_id = chat_id

    async def send(self, monitor: Monitor, incident: Incident, recovered: bool) -> None:
        state = _notification_state(incident, recovered)
        text = f"{monitor.name}: {state}. {incident.last_error or ''}".strip()
        await self.post({"chat_id": self.chat_id, "text": text})


class DiscordNotifier(JsonHttpNotifier):
    name = "discord"

    def __init__(self, endpoint: str):
        self.endpoint = endpoint

    async def send(self, monitor: Monitor, incident: Incident, recovered: bool) -> None:
        state = _notification_state(incident, recovered)
        await self.post({"content": f"{monitor.name}: {state}. {incident.last_error or ''}"})


class WebhookNotifier(JsonHttpNotifier):
    name = "webhook"

    def __init__(self, endpoint: str):
        self.endpoint = endpoint

    async def send(self, monitor: Monitor, incident: Incident, recovered: bool) -> None:
        await self.post(
            {
                "event": (
                    "monitor_recovered"
                    if recovered
                    else "ssl_expiring"
                    if incident.status == "ssl_expiring"
                    else "monitor_down"
                ),
                "monitor_id": monitor.id,
                "monitor": monitor.name,
                "target": monitor.target,
                "started_at": incident.started_at.isoformat(),
                "resolved_at": incident.resolved_at.isoformat() if incident.resolved_at else None,
                "error": incident.last_error,
            }
        )


def configured_notifiers() -> list[Notifier]:
    settings = get_settings()
    notifiers: list[Notifier] = []
    if settings.telegram_bot_token and settings.telegram_chat_id:
        notifiers.append(TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id))
    if settings.discord_webhook_url:
        notifiers.append(DiscordNotifier(settings.discord_webhook_url))
    if settings.generic_webhook_url:
        notifiers.append(WebhookNotifier(settings.generic_webhook_url))
    return notifiers


async def notify(monitor: Monitor, incident: Incident, recovered: bool) -> None:
    for notifier in configured_notifiers():
        await notifier.send_with_retry(monitor, incident, recovered)


async def notify_ssl_expiring(monitor: Monitor, days_remaining: int) -> bool:
    from datetime import datetime, timezone

    notifiers = configured_notifiers()
    if not notifiers:
        return False
    incident = Incident(
        id=0,
        monitor_id=monitor.id,
        started_at=datetime.now(timezone.utc),
        status="ssl_expiring",
        last_error=f"TLS certificate expires in {days_remaining} days",
    )
    for notifier in notifiers:
        await notifier.send_with_retry(monitor, incident, recovered=False)
    return True


async def test_notifications() -> dict[str, bool]:
    from datetime import datetime, timezone

    monitor = Monitor(id=0, name="Uptime Pulse test", target="https://example.com")
    incident = Incident(
        id=0,
        monitor_id=0,
        started_at=datetime.now(timezone.utc),
        status="open",
        last_error="Test notification",
    )
    return {
        notifier.name: await notifier.send_with_retry(monitor, incident, recovered=False)
        for notifier in configured_notifiers()
    }
