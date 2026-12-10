import time

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import RULES, error


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("MONITOR_LOG_PATH", "/var/log/claims-app.log")
    monkeypatch.setenv("MONITOR_HEALTH_URL", "http://api:8080/actuator/health")
    monkeypatch.setenv("MONITOR_SCAN_INTERVAL_SECONDS", "10")
    monkeypatch.setenv("MONITOR_NOTIFY_SEVERITIES", "P1, P2, P3")
    monkeypatch.setenv("MONITOR_METRICS_URL", "http://api:8080/actuator/prometheus")
    monkeypatch.setenv("MONITOR_CLOUDWATCH_LOG_GROUP", "/ecs/claims-api")
    s = Settings.from_env()
    assert s.log_path == "/var/log/claims-app.log"
    assert s.health_url == "http://api:8080/actuator/health"
    assert s.scan_interval_seconds == 10
    assert s.notify_severities == ["P1", "P2", "P3"]
    assert s.slack_webhook_url is None
    assert s.metrics_url == "http://api:8080/actuator/prometheus"
    assert s.cloudwatch_log_group == "/ecs/claims-api"
    assert s.cloudwatch_lookback_minutes == 15


def test_background_loop_scans_log_file(tmp_path):
    log = tmp_path / "claims-app.log"
    log.write_text("\n".join(error(f"2026-11-27T09:01:0{i}.000", "DATABASE_UNAVAILABLE", 503) for i in range(4)) + "\n")
    # File-based SQLite (as in production): the scan thread and API requests use separate connections.
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'monitor.db'}", rules_path=str(RULES),
                        log_path=str(log), scan_interval_seconds=1)
    with TestClient(create_app(settings, start_background=True)) as c:
        for _ in range(50):
            items = c.get("/api/incidents").json()
            if items:
                break
            time.sleep(0.1)
        assert items and items[0]["severity"] == "P1"


def test_background_loop_survives_missing_file(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'monitor.db'}", rules_path=str(RULES),
                        log_path=str(tmp_path / "not-yet.log"), scan_interval_seconds=1)
    with TestClient(create_app(settings, start_background=True)) as c:
        time.sleep(0.3)
        assert c.get("/health").status_code == 200
