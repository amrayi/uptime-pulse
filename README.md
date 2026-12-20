# Uptime Pulse

A self-hosted uptime monitoring service and public status page. The implementation is being built in phases; this initial platform-compatibility phase provides a containerized FastAPI service and `/health` endpoint.

## Platform and deployment assumptions

- Bavrik's published docs say the service receives `PORT` (documented default: 3000), should listen on `0.0.0.0`, and supports a configurable health path. This project uses `/health` and honors `PORT` (falling back to 8000 for local use); configure the project's internal port to match the runtime value.
- The workspace assistant's response supplied by the project owner states that managed PostgreSQL and persistent volumes are available, outbound internet is allowed, and the free tier has 256 MB RAM. These details are treated as workspace-specific operational input, not independently verified public documentation. Create PostgreSQL in the panel and provide its connection string via `DATABASE_URL` for deployment.
- That same response indicates some projects may sleep. An in-process scheduler cannot provide reliable checks while the service sleeps; use an always-on plan or an external scheduler/worker for reliable monitoring. This service is deliberately single-process and single-worker.
- Python base image mirror availability and package-index access were not confirmed in public docs. The Docker build uses `python:3.12-slim` and installs pinned packages from `requirements.txt`; validate build access in the workspace.
- No credentials or real deployment values belong in the repository. Set `ADMIN_TOKEN` and `DATABASE_URL` as runtime environment variables.

## Local run

Python 3.12 is expected by the project configuration.

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
ADMIN_TOKEN='use-a-long-random-secret' uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Then request `http://localhost:8000/health`; the expected response is `{"status":"ok"}`.

## Container

```sh
docker build -t uptime-pulse .
docker run --rm -e PORT=8000 -e ADMIN_TOKEN='use-a-long-random-secret' -p 8000:8000 uptime-pulse
```

The image runs as a non-root user and starts exactly one Uvicorn worker. The application applies Alembic migrations at startup. Use managed PostgreSQL for production data; SQLite is intended for local development. The workspace owner reports that Bavrik offers managed PostgreSQL and persistent volumes, and that outbound internet access is enabled. Those workspace-specific details have not been independently verified from the public docs.

## Current MVP functionality

- Admin API: `POST/GET /api/monitors`, `GET/PATCH/DELETE /api/monitors/{id}`, immediate check at `POST /api/monitors/{id}/check`, and result history at `GET /api/monitors/{id}/results`.
- Admin auth: send `Authorization: Bearer $ADMIN_TOKEN`. The browser panel at `/admin` keeps the token in local storage; use it only on a trusted browser.
- Public page at `/` and public JSON at `/api/status` show public monitor state and measured uptime for 24 hours, 7 days, and 30 days.
- HTTP monitors are checked asynchronously; active monitors are restored from the database into APScheduler at startup. Unresolvable domains can be added and then register a failed check; private, loopback, link-local, and reserved destinations are rejected unless `ALLOW_PRIVATE_TARGETS=true`.
- Result history older than `RETENTION_DAYS` is deleted daily. UTC timestamps are used.
- `/metrics` exports Prometheus check totals/durations, monitor-up state, API RED metrics, and current scheduler job count. Monitor IDs are the bounded monitor labels.
- An incident opens after `FAILURE_THRESHOLD` consecutive failed checks, closes on the first success, and triggers configured Telegram, Discord, and/or generic webhook notifications. Each delivery attempts up to three times with exponential backoff. `/api/incidents` is admin-only; `/incidents` shows recent incidents for public monitors. `/api/notifications/test` sends a test alert to configured channels.
- Admin API calls are rate-limited in memory per client address. This limit resets on process restart and is intended as a basic safeguard, not a distributed rate limiter.

The scheduler runs in the web process, so keep exactly one worker and one service replica. If the platform sleeps the service, checks pause while it sleeps; use an always-on plan or an external scheduler for dependable uptime monitoring. Supported checks are HTTP, TCP (`host:port`), DNS (A/AAAA/CNAME lookup with optional expected value), and TLS/SSL (host or URL, default port 443). SSL expiry is exported as a metric and produces a notification under 14 days when a notifier is configured. Uptime badges are available at `/badge/{monitor_id}.svg?period=24h|7d|30d` and cached for one minute. Add one to a project README after replacing the example domain and monitor ID:

```md
![Uptime](https://status.example.com/badge/1.svg?period=24h)
```

For tests and linting, install `requirements-dev.txt`, then run `pytest` and `ruff check app tests migrations`.
