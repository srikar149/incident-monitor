import httpx
import pytest
from fastapi.testclient import TestClient

from app import incidents as svc
from app.config import Settings
from app.main import create_app
from app.probe import fetch_metrics_text, measure, sample_values
from app.rules import MetricRule, load_rules
from tests.conftest import RULES, SAMPLE_LOG

SPRING_METRICS = """# HELP hikaricp_connections_pending Pending threads
# TYPE hikaricp_connections_pending gauge
hikaricp_connections_pending{pool="HikariPool-1",} %s
# HELP process_cpu_usage The recent cpu usage for the JVM process
# TYPE process_cpu_usage gauge
process_cpu_usage %s
# HELP http_server_requests_seconds_count
# TYPE http_server_requests_seconds_count counter
http_server_requests_seconds_count{method="GET",status="200",uri="/api/claims",} 42.0
http_server_requests_seconds_count{method="GET",status="500",uri="/api/claims",} 3.0
"""


def page(pending=0.0, cpu=0.1):
    return SPRING_METRICS % (pending, cpu)


def test_measure_sum_max_and_labels():
    samples = sample_values(page())
    total = MetricRule(id="a", title="A", severity="P3", metric="http_server_requests_seconds_count", threshold=1)
    errors = MetricRule(id="b", title="B", severity="P3", metric="http_server_requests_seconds_count",
                        threshold=1, labels=(("status", "500"),), aggregate="max")
    missing = MetricRule(id="c", title="C", severity="P3", metric="nope", threshold=1)
    assert measure(total, samples) == 45.0
    assert measure(errors, samples) == 3.0
    assert measure(missing, samples) is None


def test_metric_rules_loaded_and_validated(ruleset):
    assert [m.id for m in ruleset.metric_rules] == ["db_pool_saturation", "high_cpu"]
    with pytest.raises(ValueError, match="aggregate"):
        MetricRule(id="x", title="X", severity="P1", metric="m", threshold=1, aggregate="avg")
    with pytest.raises(ValueError, match="for_checks"):
        MetricRule(id="x", title="X", severity="P1", metric="m", threshold=1, for_checks=0)


def test_alert_needs_consecutive_breaches(monitor, session_factory):
    saturated = lambda url: page(pending=12)  # noqa: E731
    healthy = lambda url: page(pending=0)  # noqa: E731

    assert monitor.run_metrics_probe("http://api/actuator/prometheus", saturated).alerts == 0  # 1st breach
    assert monitor.run_metrics_probe("http://api/actuator/prometheus", healthy).alerts == 0    # reset
    assert monitor.run_metrics_probe("http://api/actuator/prometheus", saturated).alerts == 0
    result = monitor.run_metrics_probe("http://api/actuator/prometheus", saturated)            # 2nd in a row
    assert len(result.incidents_opened) == 1
    with session_factory() as s:
        incident = svc.list_incidents(s)[0]
    assert (incident.fingerprint, incident.severity, incident.runbook) == ("db_pool_saturation", "P2", "RB-001")
    assert "hikaricp_connections_pending = 12" in incident.summary
    assert monitor.last_probe["db_pool_saturation"] == 12.0


def test_probe_failure_is_tolerated(monitor):
    def broken(url):
        raise httpx.ConnectError("refused")
    assert monitor.run_metrics_probe("http://api/actuator/prometheus", broken).alerts == 0


def test_fetch_metrics_text():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=page())))
    assert "process_cpu_usage" in fetch_metrics_text("http://api/actuator/prometheus", client)


def test_prometheus_endpoint_exposes_monitor_metrics(clock):
    settings = Settings(database_url="sqlite://", rules_path=str(RULES))
    with TestClient(create_app(settings, start_background=False, clock=clock)) as c:
        with SAMPLE_LOG.open("rb") as fh:
            c.post("/api/ingest/file", files={"file": ("a.log", fh, "text/plain")})
        text = c.get("/metrics").text
    assert 'monitor_incidents_open{severity="P1"} 1.0' in text
    assert 'monitor_incidents_opened_total{severity="P3"} 2.0' in text
    assert 'monitor_alerts_total{rule="database_errors",severity="P1"} 2.0' in text
    assert 'monitor_log_events_ingested_total{kind="REQUEST"}' in text


def test_metrics_probe_endpoint(clock):
    settings = Settings(database_url="sqlite://", rules_path=str(RULES))
    with TestClient(create_app(settings, start_background=False, clock=clock)) as c:
        assert c.post("/api/metrics-probe").status_code == 400


def test_rule_ids_unique_across_sections(tmp_path):
    p = tmp_path / "r.yaml"
    p.write_text("""
rules:
  - {id: a, title: A, severity: P1, metric: category_count, category: DATABASE, threshold: 1}
metric_rules:
  - {id: a, title: B, severity: P2, metric: m, threshold: 1}
""")
    with pytest.raises(ValueError, match="unique"):
        load_rules(p)
