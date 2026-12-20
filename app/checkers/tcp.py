import asyncio


async def check_tcp(host: str, port: int, timeout: int):
    writer = None
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
        return True, None, None
    except (OSError, asyncio.TimeoutError) as exc:
        return False, None, f"TCP connection failed: {type(exc).__name__}"
    finally:
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
