from datetime import datetime

from app import incidents as svc
from app.health import HealthResult
from app.models import LogEvent
from tests.conftest import SAMPLE_LOG, access, error


def incidents_by_rule(session_factory):
    with session_factory() as s:
        return {i.fingerprint: i for i in svc.list_incidents(s)}


def test_sample_log_raises_one_incident_per_scenario(monitor, session_factory, notifier):
    result = monitor.scan_file(str(SAMPLE_LOG))

    found = incidents_by_rule(session_factory)
    assert set(found) == {"database_errors", "slow_responses", "auth_failures", "server_error_rate"}
    assert found["database_errors"].severity == "P1"
    assert found["database_errors"].first_seen == datetime(2026, 11, 27, 9, 20)
    assert found["slow_responses"].first_seen == datetime(2026, 11, 27, 10, 5)
    assert found["auth_failures"].first_seen == datetime(2026, 11, 27, 10, 40)
    assert found["server_error_rate"].first_seen == datetime(2026, 11, 27, 11, 10)  # the NPE bug, not the DB outage
    assert "DATABASE_UNAVAILABLE" in found["database_errors"].evidence
    assert len(result.incidents_opened) == 4

    # Only P1/P2 incidents notify.
    assert len(notifier.sent) == 2
    assert any("Database connectivity failure" in m for m in notifier.sent)


def test_rescanning_is_idempotent(monitor, session_factory):
    monitor.scan_file(str(SAMPLE_LOG))
    again = monitor.scan_file(str(SAMPLE_LOG))
    assert (again.entries, again.alerts) == (0, 0)
    assert len(incidents_by_rule(session_factory)) == 4


def test_tail_reads_only_complete_new_lines(monitor, session_factory, tmp_path):
    log = tmp_path / "app.log"
    log.write_text(access("2026-11-27T09:00:01.000") + "\n" + access("2026-11-27T09:00:02.000")[:40])
    assert monitor.scan_file(str(log)).entries == 1  # partial second line is left for later

    with log.open("a") as fh:
        fh.write(access("2026-11-27T09:00:02.000")[40:] + "\n")
    assert monitor.scan_file(str(log)).entries == 1

    with session_factory() as s:
        assert s.query(LogEvent).count() == 2


def test_rotated_log_is_read_from_start(monitor, tmp_path):
    log = tmp_path / "app.log"
    log.write_text("\n".join(access(f"2026-11-27T09:00:0{i}.000") for i in range(5)) + "\n")
    assert monitor.scan_file(str(log)).entries == 5
    log.write_text(access("2026-11-27T09:10:00.000") + "\n")  # smaller file = rotated
    assert monitor.scan_file(str(log)).entries == 1


def test_missing_file_raises(monitor, tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError):
        monitor.scan_file(str(tmp_path / "nope.log"))


def test_threshold_crossed_across_two_ingests(monitor, session_factory):
    lines = [error(f"2026-11-27T09:01:0{i}.000", "DATABASE_UNAVAILABLE", 503) for i in range(2)]
    assert monitor.ingest_lines(lines).alerts == 0
    more = monitor.ingest_lines([error("2026-11-27T09:02:00.000", "DATABASE_UNAVAILABLE", 503)])
    assert more.incidents_opened == ["INC-000001"]


def test_health_check_opens_p1_after_consecutive_failures(monitor, session_factory, notifier):
    down = lambda url: HealthResult(False, "unreachable: ConnectError")  # noqa: E731
    up = lambda url: HealthResult(True, "status UP")  # noqa: E731

    assert monitor.run_health_check("http://app/health", down).alerts == 0  # 1st failure: wait
    result = monitor.run_health_check("http://app/health", down)             # 2nd failure: alert
    assert len(result.incidents_opened) == 1
    incident = incidents_by_rule(session_factory)["service_down"]
    assert (incident.severity, incident.runbook) == ("P1", "RB-005")
    assert "unreachable" in incident.evidence
    assert notifier.sent

    monitor.run_health_check("http://app/health", up)
    assert monitor.consecutive_health_failures == 0
    assert monitor.last_health.up


def test_purge_removes_old_events(monitor, session_factory, clock):
    monitor.ingest_lines([access("2026-11-01T09:00:00.000"), access("2026-11-27T09:00:00.000")])
    assert monitor.purge_old_events(retention_days=7) == 1
    with session_factory() as s:
        assert s.query(LogEvent).count() == 1


def test_lines_without_events_are_cheap(monitor):
    result = monitor.ingest_lines(["2026-11-27T09:00:00.000 INFO  [main] c.s.claims.ClaimsApplication - Started"])
    assert (result.entries, result.events, result.alerts) == (1, 0, 0)
