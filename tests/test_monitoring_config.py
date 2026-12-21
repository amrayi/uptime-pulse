import json
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]


def test_prometheus_scrapes_deployed_https_endpoint_and_loads_alerts():
    config = yaml.safe_load((ROOT / "monitoring/prometheus.yml").read_text())
    assert config["scrape_configs"][0]["job_name"] == "uptime-pulse"
    scrape = config["scrape_configs"][0]
    assert scrape["scheme"] == "https"
    assert scrape["metrics_path"] == "/metrics"
    assert scrape["static_configs"][0]["targets"] == ["p-uptime-pulse.apps.bavrik.ir"]
    assert "uptime-pulse-alerts.yml" in config["rule_files"]


def test_prometheus_alert_rules_cover_service_monitor_and_tls():
    rules = yaml.safe_load((ROOT / "monitoring/uptime-pulse-alerts.yml").read_text())
    alerts = rules["groups"][0]["rules"]
    names = {rule["alert"] for rule in alerts}
    assert {
        "UptimePulseScrapeUnavailable",
        "UptimePulseMonitorDown",
        "UptimePulseHighCheckFailureRate",
        "UptimePulseSslExpiringSoon",
    } <= names
    assert all(rule.get("expr") and rule.get("for") for rule in alerts)


def test_grafana_dashboard_has_monitor_and_latency_panels():
    dashboard = json.loads((ROOT / "monitoring/grafana-dashboard.json").read_text())
    queries = [target["expr"] for panel in dashboard["panels"] for target in panel["targets"]]
    assert any("uptime_monitor_up" in query for query in queries)
    assert any("uptime_check_duration_seconds_bucket" in query for query in queries)
    assert dashboard["title"] == "Uptime Pulse"
