from datetime import datetime, timedelta

import pytest

from app import incidents as svc
from app.detector import Alert
from app.models import Incident
from app.rules import Rule

DB = Rule(id="database_errors", title="DB down", severity="P2", metric="category_count", category="DATABASE",
          threshold=3, runbook="RB-001")
DB_P1 = Rule(id="database_errors", title="DB down", severity="P1", metric="category_count", category="DATABASE",
             threshold=3, runbook="RB-001")
W0 = datetime(2026, 11, 27, 9, 0)


def alert(rule=DB, minutes=0, value=5.0):
    start = W0 + timedelta(minutes=minutes)
    return Alert(rule=rule, window_start=start, window_end=start + timedelta(minutes=5), value=value)


def test_first_alert_opens_incident(session_factory, clock):
    with session_factory.begin() as s:
        out = svc.record_alert(s, alert(), ["line 1", "line 2"], clock())
        assert out.created and not out.escalated
        inc = out.incident
        assert inc.key == "INC-000001"
        assert (inc.status, inc.severity, inc.runbook, inc.occurrences) == ("OPEN", "P2", "RB-001", 1)
        assert inc.evidence == "line 1\nline 2"
        assert inc.opened_at == clock()


def test_same_window_is_recorded_once(session_factory, clock):
    with session_factory.begin() as s:
        assert svc.record_alert(s, alert(), [], clock()) is not None
        assert svc.record_alert(s, alert(), [], clock()) is None


def test_nearby_windows_group_into_one_incident(session_factory, clock):
    with session_factory.begin() as s:
        first = svc.record_alert(s, alert(minutes=0), [], clock()).incident
        second = svc.record_alert(s, alert(minutes=5), [], clock())
        assert not second.created
        assert second.incident.id == first.id
        assert first.occurrences == 2
        assert first.last_seen == W0 + timedelta(minutes=5)


def test_recurrence_after_grouping_window_opens_new_incident(session_factory, clock):
    with session_factory.begin() as s:
        first = svc.record_alert(s, alert(minutes=0), [], clock(), grouping_minutes=30).incident
        later = svc.record_alert(s, alert(minutes=60), [], clock(), grouping_minutes=30)
        assert later.created
        assert later.incident.id != first.id


def test_resolved_incident_is_not_reused(session_factory, clock):
    with session_factory.begin() as s:
        first = svc.record_alert(s, alert(minutes=0), [], clock()).incident
        svc.resolve(s, first.id, "pool exhausted", "restarted db", clock())
        again = svc.record_alert(s, alert(minutes=5), [], clock())
        assert again.created


def test_more_severe_alert_escalates(session_factory, clock):
    with session_factory.begin() as s:
        svc.record_alert(s, alert(DB, minutes=0), [], clock())
        out = svc.record_alert(s, alert(DB_P1, minutes=5), [], clock())
        assert out.escalated
        assert out.incident.severity == "P1"


def test_acknowledge_and_resolve_lifecycle(session_factory, clock):
    with session_factory.begin() as s:
        inc = svc.record_alert(s, alert(), [], clock()).incident
        clock.advance(minutes=4)
        svc.acknowledge(s, inc.id, "srikar", clock())
        assert (inc.status, inc.assignee) == ("ACKNOWLEDGED", "srikar")
        with pytest.raises(svc.InvalidIncidentState):
            svc.acknowledge(s, inc.id, "someone", clock())
        clock.advance(minutes=26)
        svc.resolve(s, inc.id, "Connection pool exhausted", "Raised pool size", clock())
        assert inc.status == "RESOLVED"
        assert inc.resolved_at - inc.opened_at == timedelta(minutes=30)
        with pytest.raises(svc.InvalidIncidentState):
            svc.resolve(s, inc.id, "again", "again", clock())


def test_resolving_without_ack_sets_ack_time(session_factory, clock):
    with session_factory.begin() as s:
        inc = svc.record_alert(s, alert(), [], clock()).incident
        clock.advance(minutes=10)
        svc.resolve(s, inc.id, "root cause", "fixed it", clock(), assignee="srikar")
        assert inc.acknowledged_at == inc.resolved_at
        assert inc.assignee == "srikar"


def test_unknown_incident(session_factory, clock):
    with session_factory() as s:
        with pytest.raises(svc.IncidentNotFound):
            svc.get_incident(s, 999)


def test_support_metrics(session_factory, clock):
    with session_factory.begin() as s:
        a = svc.record_alert(s, alert(minutes=0), [], clock()).incident
        b = svc.record_alert(s, alert(DB_P1, minutes=120), [], clock()).incident  # separate incident (gap)
        clock.advance(minutes=10)
        svc.acknowledge(s, a.id, "x", clock())
        clock.advance(minutes=20)
        svc.resolve(s, a.id, "root cause", "resolution", clock())  # MTTR 30, MTTA 10
        m = svc.support_metrics(s)
    assert m["total_incidents"] == 2
    assert m["open_incidents"] == 1
    assert m["open_by_severity"] == {"P1": 1, "P2": 0, "P3": 0, "P4": 0}
    assert m["mtta_minutes"] == 10.0
    assert m["mttr_minutes"] == 30.0
    assert isinstance(b, Incident)


def test_list_orders_active_and_severe_first(session_factory, clock):
    p3 = Rule(id="slow", title="Slow", severity="P3", metric="p95_duration_ms", threshold=1)
    other_p1 = Rule(id="other", title="Other", severity="P1", metric="p95_duration_ms", threshold=1)
    with session_factory.begin() as s:
        low = svc.record_alert(s, alert(p3), [], clock()).incident
        high = svc.record_alert(s, alert(DB_P1), [], clock()).incident
        done = svc.record_alert(s, alert(other_p1), [], clock()).incident
        svc.resolve(s, done.id, "root cause", "resolution", clock())
        ordered = [i.id for i in svc.list_incidents(s)]
        assert ordered == [high.id, low.id, done.id]
        assert [i.id for i in svc.list_incidents(s, status="RESOLVED")] == [done.id]
        assert [i.id for i in svc.list_incidents(s, severity="P3")] == [low.id]
