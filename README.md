# Uptime Pulse

[![CI](https://github.com/amrayi/uptime-pulse/actions/workflows/ci.yml/badge.svg)](https://github.com/amrayi/uptime-pulse/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)

A single-service uptime monitor with a public status page. It checks HTTP(S), TCP, DNS, and TLS endpoints, stores results and incidents, exposes Prometheus metrics, and sends incident notifications to Telegram, Discord, or a generic webhook.

## Contents

- [Features](#features)
- [Screenshots](#screenshots)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Docker](#docker)
- [Configuration](#configuration)
- [HTTP API](#http-api)
- [Monitoring and alerting](#monitoring-and-alerting)
- [Deployment on Bavrik](#deployment-on-bavrik)
- [Limitations](#limitations)

## Features

- **Public status page** with latest state, 24h / 7d / 30d check-based uptime, recent check history, and response-time sparklines.
- **Admin panel and REST API** for monitors, results, incidents, and test notifications.
- **Multiple check types:** HTTP status and keyword, TCP `host:port`, DNS (A/AAAA/CNAME) with an optional expected value, and TLS certificate expiry.
- **SSRF protection:** private, loopback, link-local, and reserved addresses are blocked by default.
- **Incidents and notifications** after a configurable number of consecutive failures.
- **Observability:** Prometheus metrics, SVG uptime badges, and a starter Grafana dashboard.
- **Storage:** SQLite for development, PostgreSQL for production, with Alembic migrations on startup and scheduled result retention.

## Screenshots

### Public status page

![Uptime Pulse public status page](docs/screenshots/status-page.png)

### Admin monitors

![Uptime Pulse admin monitors](docs/screenshots/admin-monitors.png)

### Prometheus scrape target

![Prometheus Targets showing Uptime Pulse as UP](docs/screenshots/prometheus-targets.png)

### Grafana dashboard

![Grafana Uptime Pulse dashboard](docs/screenshots/grafana-dashboard.png)

### Email alert (via Alertmanager)

![Example Uptime Pulse email alert](docs/screenshots/alertmanager-email.png)

## Architecture

FastAPI serves the public page, admin interface, REST API, health check, metrics, and badges. SQLAlchemy persists monitors, checks, and incidents. APScheduler runs inside the application process and uses async checkers. All check types share one result pipeline, after which incident transitions and notifiers are applied.

> [!IMPORTANT]
> Run **one Uvicorn worker and one service replica**. Each extra worker or replica starts its own scheduler and duplicates checks. To scale out, move scheduling to a dedicated service or add leader election. Checks also pause while a sleeping service is asleep.

## Quick start

Requires Python 3.12.

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
# Replace ADMIN_TOKEN in .env with a long random value.
uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1
```

Open `http://localhost:8000/`. Health is at `GET /health` and interactive API docs are at `/docs`. Data is stored in `./data/pulse.db` by default.

### Tests and lint

```sh
ruff check app tests migrations
pytest --cov=app --cov-report=term-missing --cov-fail-under=70
```

CI runs lint, tests with a 70% coverage gate, and a Docker build on pull requests to `main` and on pushes to `main` or `arena/**`.

## Docker

```sh
docker build -t uptime-pulse .
docker run --rm -e PORT=8000 -e ADMIN_TOKEN='replace-with-a-long-random-secret' \
  -p 8000:8000 uptime-pulse
```

The container runs as a non-root user, logs to stdout, binds to `0.0.0.0`, and starts one worker. Set the platform's service port to the value it injects as `PORT`. The `/health` endpoint returns 503 if the database is unavailable.

## Configuration

All configuration comes from environment variables. Never commit `.env`, database credentials, notification tokens, or production values.

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `8000` | Listening port. The platform may inject its own value. |
| `DATABASE_URL` | `sqlite:///./data/pulse.db` | SQLAlchemy URL. `postgres://` and `postgresql://` are normalized to psycopg 3. |
| `ADMIN_TOKEN` | **required** | Admin Bearer token. The app refuses to start when empty. |
| `SITE_TITLE` | `Uptime Pulse` | Public page title. |
| `BASE_URL` | empty | Canonical public URL. |
| `RETENTION_DAYS` | `30` | Days to keep check results. |
| `DEFAULT_INTERVAL` | `60` | Default check interval (seconds). |
| `MIN_INTERVAL` | `30` | Minimum check interval (seconds). |
| `FAILURE_THRESHOLD` | `2` | Consecutive failures that open an incident. |
| `ALLOW_PRIVATE_TARGETS` | `false` | Allow private/local targets. Do not enable for untrusted admins. |
| `TELEGRAM_BOT_TOKEN` | empty | Telegram Bot API token. Requires `TELEGRAM_CHAT_ID`. |
| `TELEGRAM_CHAT_ID` | empty | Destination chat or channel ID. |
| `DISCORD_WEBHOOK_URL` | empty | Discord incoming webhook. |
| `GENERIC_WEBHOOK_URL` | empty | Generic JSON webhook. |
| `LOG_LEVEL` | `INFO` | Python logging level. |
| `MAX_MONITORS` | `50` | Maximum number of monitors. |
| `METRICS_TOKEN` | empty | Bearer token for `/metrics`. Metrics are public when empty. |

Notifications are retried three times with exponential backoff. A notifier failure is logged and does not fail the check.

## HTTP API

### Public

| Endpoint | Description |
| --- | --- |
| `GET /` | Public status page |
| `GET /api/status` | JSON status of public monitors |
| `GET /health` | Application and database health |
| `GET /metrics` | Prometheus metrics (protected if `METRICS_TOKEN` is set) |
| `GET /badge/{monitor_id}.svg?period=24h\|7d\|30d` | Cached SVG uptime badge |
| `GET /incidents` | Recent incidents for public monitors |

### Admin

These require `Authorization: Bearer <ADMIN_TOKEN>`:

| Endpoint | Description |
| --- | --- |
| `POST`, `GET /api/monitors` | Create and list monitors |
| `GET`, `PATCH`, `DELETE /api/monitors/{id}` | Manage a monitor |
| `POST /api/monitors/{id}/check` | Run a check now |
| `GET /api/monitors/{id}/results?from=&to=&limit=100` | Results (ISO-8601 range) |
| `GET /api/incidents?status=open\|resolved` | List incidents |
| `POST /api/notifications/test` | Send a test notification |

The `/admin` panel stores the token in browser local storage, so use only a trusted browser and clear it when finished. Admin endpoints have a basic in-memory, per-client rate limit. A hostname that does not resolve yet can be registered; its checks fail until it resolves to a safe address.

### Uptime badge

Replace the domain and monitor ID:

```md
![Uptime](https://status.example.com/badge/1.svg?period=24h)
```

## Monitoring and alerting

The `monitoring/` directory contains:

- `prometheus.yml`: scrapes the deployed HTTPS target every 30 seconds.
- `uptime-pulse-alerts.yml`: alerts for scrape outages, targets down, high failure rates, and expiring TLS certificates.
- `grafana-dashboard.json`: importable dashboard. Add a Prometheus data source, import the file, and select that source.

Prometheus, Grafana, and Alertmanager are separate services that you install and run yourself. Scrapes and alerts pause while their host is asleep or offline.

### Protecting metrics

When `METRICS_TOKEN` is set, uncomment the `authorization` block in `monitoring/prometheus.yml` and create the referenced credentials file on the Prometheus host. It must contain the exact token, be readable by the Prometheus service account, and never be committed.

### Email alerts

Prometheus evaluates rules but does not send email. Run Alertmanager, point `alerting.alertmanagers` at it (locally, usually `localhost:9093`), and configure an email receiver. For Gmail, use `smtp.gmail.com:587` with a Google App Password. Keep SMTP credentials in a restricted local file and validate both configurations before restarting.

`UptimePulseSslExpiringSoon` fires when a certificate has fewer than 14 days remaining. The TLS dashboard panel stays empty until an SSL or HTTPS monitor produces an expiry metric.

## Deployment on Bavrik

Live instance: <https://p-uptime-pulse.apps.bavrik.ir/>

- Bavrik builds the root `Dockerfile` and injects `PORT` (documented default: 3000). Set the runtime port to match it.
- Set the health check path to `/health`.
- The free tier has a 256 MB memory limit, does not include managed PostgreSQL, and services may sleep (which pauses checks).
- Without a persistent volume, the SQLite database can be lost when the container is replaced. Attach a volume at `/app/data` or use an external database.

Platform limits may change, so check Bavrik's current documentation.

## Limitations

Uptime Pulse is not a replacement for a managed, multi-replica monitoring platform. The scheduler is single-process, rate limiting is in-memory, and notifications are best-effort.