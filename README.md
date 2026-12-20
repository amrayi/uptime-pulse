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

The image runs as a non-root user and starts exactly one Uvicorn worker. Mount persistent storage or use managed PostgreSQL for production data once the database phase is implemented.
