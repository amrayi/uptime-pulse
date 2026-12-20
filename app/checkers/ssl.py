import asyncio
import ssl
from datetime import datetime, timezone


async def check_ssl(host: str, port: int, timeout: int):
    context = ssl.create_default_context()
    writer = None
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=context, server_hostname=host), timeout=timeout
        )
        ssl_object = writer.get_extra_info("ssl_object")
        certificate = ssl_object.getpeercert() if ssl_object else None
        if not certificate or "notAfter" not in certificate:
            return False, None, "TLS certificate expiry unavailable", None
        expiry = datetime.strptime(certificate["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(
            tzinfo=timezone.utc
        )
        days_remaining = (expiry - datetime.now(timezone.utc)).days
        return True, None, None, days_remaining
    except (OSError, asyncio.TimeoutError, ssl.SSLError, ValueError) as exc:
        return False, None, f"TLS connection failed: {type(exc).__name__}", None
    finally:
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, ssl.SSLError):
                pass
