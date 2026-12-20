from contextlib import asynccontextmanager
import logging
import os

from fastapi import FastAPI

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
)
logger = logging.getLogger("uptime_pulse")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not os.getenv("ADMIN_TOKEN"):
        raise RuntimeError("ADMIN_TOKEN must be configured")
    logger.info("Uptime Pulse starting")
    yield
    logger.info("Uptime Pulse stopping")


app = FastAPI(title=os.getenv("SITE_TITLE", "Uptime Pulse"), lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
