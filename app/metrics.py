from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

CHECKS_TOTAL = Counter("uptime_check_total", "Monitor check outcomes", ["monitor", "result"])
CHECK_DURATION = Histogram("uptime_check_duration_seconds", "Monitor check duration", ["monitor"])
MONITOR_UP = Gauge("uptime_monitor_up", "Whether a monitor is currently up", ["monitor"])
HTTP_REQUESTS_TOTAL = Counter(
    "uptime_http_requests_total", "HTTP requests handled by the API", ["method", "path", "status"]
)
HTTP_REQUEST_DURATION = Histogram(
    "uptime_http_request_duration_seconds", "API request duration", ["method", "path"]
)
SCHEDULER_JOBS = Gauge("uptime_scheduler_jobs", "Number of scheduled jobs")
SSL_DAYS_REMAINING = Gauge(
    "uptime_ssl_days_remaining", "Days remaining before the TLS certificate expires", ["monitor"]
)


def record_check(monitor_id: int, is_up: bool, duration_ms: float) -> None:
    monitor = str(monitor_id)
    result = "up" if is_up else "down"
    CHECKS_TOTAL.labels(monitor=monitor, result=result).inc()
    CHECK_DURATION.labels(monitor=monitor).observe(duration_ms / 1000)
    MONITOR_UP.labels(monitor=monitor).set(1 if is_up else 0)


def record_ssl_days(monitor_id: int, days_remaining: int) -> None:
    SSL_DAYS_REMAINING.labels(monitor=str(monitor_id)).set(days_remaining)


def metrics_payload() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
