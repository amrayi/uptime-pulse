# Uptime Pulse

Uptime Pulse is a single-service uptime monitor with a public status page. It periodically checks HTTP(S), TCP, DNS, and TLS endpoints; stores results and incidents; exposes Prometheus metrics; and sends incident notifications to Telegram, Discord, or a generic webhook.

## Features

- Public status page at `/` with the latest state, 24-hour / 7-day / 30-day check-based uptime, recent check history, and a response-time sparkline.
- Admin panel at `/admin` and Bearer-token REST endpoints for monitors, results, incidents, and test notifications.
- HTTP expected-status and expected-keyword checks; TCP `host:port`; A/AAAA/CNAME DNS resolution with an optional expected value; TLS certificate expiry monitoring.
- SSRF protections block private, loopback, link-local, and reserved addresses unless explicitly disabled with `ALLOW_PRIVATE_TARGETS=true`.
- Alembic schema migrations run during application startup; SQLAlchemy supports SQLite for development and PostgreSQL for production.
- Scheduled result retention, Prometheus metrics at `/metrics`, uptime SVG badges, and incident notifications after a configurable consecutive-failure threshold.

## Screenshots

Screenshots are stored in `docs/screenshots/` and illustrate the application and its monitoring setup. Add the files using these exact names:

| File | What it shows |
| --- | --- |
| `docs/screenshots/status-page.png` | Public Uptime Pulse status page with sample monitors and recent results. |
| `docs/screenshots/admin-monitors.png` | Admin page listing configured monitors. Hide the admin-token field before capturing. |
| `docs/screenshots/prometheus-targets.png` | Prometheus Targets page with the `uptime-pulse` scrape target showing `UP`. |
| `docs/screenshots/grafana-dashboard.png` | Grafana Uptime Pulse dashboard with monitor state, check rate, latency, and TLS expiry. |
| `docs/screenshots/alertmanager-email.png` | Optional proof of a test alert email; redact personal addresses and message identifiers. |

Do not include passwords, App Passwords, bearer tokens, authorization headers, or other secrets in screenshots. Blur personal addresses and any private hostnames where appropriate.

## Architecture and process model

FastAPI serves the public page, admin interface, REST API, health check, metrics, and badge. SQLAlchemy persists monitors, checks, and incidents. APScheduler runs within the same application process and uses async checkers. HTTP/DNS/TCP/TLS checks share a result pipeline; incident transitions and notifier adapters are applied after each result.

**Run one Uvicorn worker and one service replica.** Multiple workers or replicas each start a scheduler and can duplicate checks. If scaling out, move scheduling to a dedicated service or add leader election. Checks also stop while a sleeping service is asleep; use an always-on runtime or an external monitoring scheduler for dependable checks.

## Local development

Python 3.12 is the supported runtime.

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
# Replace ADMIN_TOKEN in .env with a long random value.
uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1
```

The app applies database migrations on startup. Open `http://localhost:8000/`; health is `GET /health`, and the interactive API docs are at `/docs`. Local default storage is `sqlite:///./data/pulse.db`.

### Tests and lint

```sh
ruff check app tests migrations
pytest --cov=app --cov-report=term-missing --cov-fail-under=70
```

CI runs lint, tests with the 70% coverage gate, and a Docker build on every pull request to `main` and on pushes to `main` or `arena/**`.

## Docker

```sh
docker build -t uptime-pulse .
docker run --rm -e PORT=8000 -e ADMIN_TOKEN='replace-with-a-long-random-secret' \
  -p 8000:8000 uptime-pulse
```

The container runs as a non-root user, writes logs to stdout, exposes port 8000, binds to `0.0.0.0`, and starts one worker. Set the platform's service port to the same value it injects as `PORT`; `EXPOSE` is only a hint. The health endpoint is `/health` and returns 503 if the database is unavailable.

## Configuration

All configuration is environment-based. Never commit `.env`, database credentials, notification tokens, or production values. `.env.example` contains placeholder values only.

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `8000` | Listening port. The platform may inject its own value. |
| `DATABASE_URL` | `sqlite:///./data/pulse.db` | SQLAlchemy database URL. PostgreSQL `postgres://` and `postgresql://` URLs are normalized to psycopg 3. |
| `ADMIN_TOKEN` | **required** | Admin Bearer token; the app refuses to start when empty. |
| `SITE_TITLE` | `Uptime Pulse` | Public page title. |
| `BASE_URL` | empty | Canonical public URL for integrations/documentation. |
| `RETENTION_DAYS` | `30` | Keep check results for this many days. |
| `DEFAULT_INTERVAL` | `60` | Interval in seconds when not supplied. |
| `MIN_INTERVAL` | `30` | Minimum allowed check interval. |
| `FAILURE_THRESHOLD` | `2` | Consecutive failures required to open an incident. |
| `ALLOW_PRIVATE_TARGETS` | `false` | Explicitly allow private/local targets; do not enable for untrusted admin users. |
| `TELEGRAM_BOT_TOKEN` | empty | Telegram Bot API token. Configure with `TELEGRAM_CHAT_ID`. |
| `TELEGRAM_CHAT_ID` | empty | Destination chat or channel ID. |
| `DISCORD_WEBHOOK_URL` | empty | Discord incoming webhook. |
| `GENERIC_WEBHOOK_URL` | empty | Generic JSON webhook endpoint. |
| `LOG_LEVEL` | `INFO` | Python logging level. |
| `MAX_MONITORS` | `50` | Maximum number of monitors per service. |
| `METRICS_TOKEN` | empty | Optional Bearer token for `/metrics`; when absent, metrics are public. |

Notification adapters retry three times with exponential backoff. A notifier failure is logged without failing the monitor check. Admin endpoints use a basic in-memory per-client rate limit; it resets on restart and is not a distributed rate limiter.

## HTTP API overview

Public:

- `GET /` — public status page.
- `GET /api/status` — JSON status for public monitors.
- `GET /health` — application/database health.
- `GET /metrics` — Prometheus exposition format. Set `METRICS_TOKEN` to require `Authorization: Bearer <METRICS_TOKEN>`; when unset, the endpoint is public.
- `GET /badge/{monitor_id}.svg?period=24h|7d|30d` — cached SVG badge for a public monitor.
- `GET /incidents` — recent incidents for public monitors.

Admin endpoints require `Authorization: Bearer <ADMIN_TOKEN>`:

- `POST /api/monitors`, `GET /api/monitors`, `GET/PATCH/DELETE /api/monitors/{id}`
- `POST /api/monitors/{id}/check`
- `GET /api/monitors/{id}/results?from=<ISO-8601>&to=<ISO-8601>&limit=100`
- `GET /api/incidents?status=open|resolved`
- `POST /api/notifications/test`

`/admin` stores the entered token in browser local storage. Use it only in a trusted browser and clear it when finished. Monitor targets are validated and checked against resolved IP ranges. A hostname that is currently unresolvable can be registered; its check will be recorded as failed until it resolves to a safe destination.

### Badge example

Replace the domain and monitor ID with your deployed service and a public monitor:

```md
![Uptime](https://status.example.com/badge/1.svg?period=24h)
```

## Prometheus, Grafana, and alerting

A starter Prometheus scrape configuration, alert rules, and Grafana dashboard are in `monitoring/`:

- `monitoring/prometheus.yml` scrapes the deployed HTTPS target every 30 seconds and loads `uptime-pulse-alerts.yml`.
- `monitoring/uptime-pulse-alerts.yml` defines alerts for scrape outages, monitored targets being down, elevated check failure rates, and TLS certificates nearing expiry.
- `monitoring/grafana-dashboard.json` is an importable dashboard. Add the Prometheus data source in Grafana, import this JSON, and select that data source when prompted.

Prometheus and Grafana are separate services; installing or deploying Uptime Pulse does not install them. Run Prometheus on a host that can reach the public service. If the laptop hosting Prometheus sleeps, shuts down, or loses connectivity, scrapes and alerts pause.

### Protecting the metrics endpoint

If `METRICS_TOKEN` is set on the application, uncomment the `authorization` block in `monitoring/prometheus.yml` and create the referenced credentials file on the Prometheus host. The file must contain the exact token value, be readable by the Prometheus service account, and must never be committed. Never put the token directly in the YAML, README, screenshots, or chat. Change the scrape target if the deployed service domain changes.

### Email notifications with Alertmanager

Prometheus evaluates the rules but does not deliver email itself. Install and run Alertmanager separately, configure the `alerting.alertmanagers` section in Prometheus to point to it (for a local install, commonly `localhost:9093`), and configure an email receiver in Alertmanager. For Gmail SMTP, use `smtp.gmail.com:587` and a Google App Password for the sending account; do not use the account's normal password. Keep SMTP credentials only in the local Alertmanager configuration, restrict that file's permissions, and never commit it. Validate both configuration files and restart the services after changes. A delivered test alert verifies the end-to-end notification route; it does not guarantee delivery while the monitoring host is offline.

The `UptimePulseSslExpiringSoon` rule fires when the monitored certificate has fewer than 14 days remaining. The TLS dashboard panel remains empty until an SSL or HTTPS monitor has produced a TLS-expiry metric.

## Bavrik deployment notes and assumptions

The public Bavrik docs state that the service receives `PORT` (documented default 3000), must bind to `0.0.0.0`, supports a configurable health path, and builds a root `Dockerfile`. Configure the runtime port to match the injected `PORT`, and set the health path to `/health`.

The project owner reports that managed PostgreSQL is not included in their free tier and that the service is deployed at `https://p-uptime-pulse.apps.bavrik.ir/`. The owner also reports a 256 MB free-tier memory limit and that free-tier services may sleep. These workspace-specific details are owner-provided and have not been independently verified through the public platform API. The app defaults to a local SQLite file at `./data/pulse.db`; without a persistent volume, this file and monitor history may be lost when the container is replaced. For durable history, attach a persistent volume at `/app/data` or use an external managed database. In-process checks pause while the service sleeps.

The Docker build uses `python:3.12-slim` and pip. Public docs say base images are mirrored internally, but availability of this specific image and package-index access should be validated by the workspace build. CI verifies Docker builds, but does not scrape the live deployment.

## Roadmap gaps

This repository is not yet a substitute for a managed, multi-replica monitoring platform. The scheduler is single-process; rate limiting is in-memory; notifications are best-effort; and a persistent volume or external database, actual notification credentials, Prometheus/Grafana runtime, and Alertmanager receiver must be configured by the operator. `METRICS_TOKEN` is optional and must also be configured as a Prometheus secret when enabled. Never put real secrets in issues, commits, or README examples.
