from datetime import datetime

import pytest

from app.classifier import Category, Event, EventKind
from app.detector import build_stats, evaluate, measure, percentile, window_start
from app.rules import Rule

START = datetime(2026, 11, 27, 9, 0)


def req(status=200, duration=20):
    return Event(timestamp=START, kind=EventKind.REQUEST, status=status, duration_ms=duration)


def err(category=Category.DATABASE):
    return Event(timestamp=START, kind=EventKind.ERROR, category=category)


def rule(**kw):
    base = dict(id="r", title="T", severity="P2", metric="status_rate", status_min=500, status_max=599,
                threshold=0.05, min_requests=20)
    base.update(kw)
    return Rule(**base)


@pytest.mark.parametrize("ts, expected", [
    (datetime(2026, 11, 27, 9, 4, 59), datetime(2026, 11, 27, 9, 0)),
    (datetime(2026, 11, 27, 9, 5, 0), datetime(2026, 11, 27, 9, 5)),
    (datetime(2026, 11, 27, 23, 59, 59), datetime(2026, 11, 27, 23, 55)),
])
def test_window_start(ts, expected):
    assert window_start(ts, 5) == expected


def test_percentile_nearest_rank():
    assert percentile([], 95) is None
    assert percentile([10], 95) == 10
    assert percentile(list(range(1, 101)), 95) == 95
    assert percentile([5, 1, 3], 50) == 3


def test_build_stats_counts_requests_and_errors():
    stats = build_stats([req(200), req(503, 5000), req(401), err(), err(Category.AUTH)], START, 5)
    assert stats.requests == 3
    assert stats.errors_5xx == 1
    assert stats.errors_4xx == 1
    assert stats.category_counts == {"DATABASE": 1, "AUTH": 1}
    assert stats.p95_ms == 5000


def test_rate_rules_need_minimum_traffic():
    stats = build_stats([req(500)] * 5, START, 5)
    assert measure(rule(), stats) is None  # 5 requests < min_requests 20
    assert evaluate(stats, [rule()]) == []


def test_rate_rule_fires_at_threshold():
    stats = build_stats([req(500)] + [req(200)] * 19, START, 5)  # exactly 5%
    alerts = evaluate(stats, [rule()])
    assert len(alerts) == 1
    assert alerts[0].value == pytest.approx(0.05)
    assert "5.0% of requests returned 500-599" in alerts[0].summary


def test_excluded_statuses_are_not_counted():
    stats = build_stats([req(401)] * 15 + [req(200)] * 5, START, 5)
    r = rule(status_min=400, status_max=499, threshold=0.3, exclude_statuses=(401,))
    assert measure(r, stats) == 0.0


def test_count_and_latency_rules():
    stats = build_stats([req(200, 3000)] * 20 + [err()] * 3, START, 5)
    db = rule(id="db", metric="category_count", category="DATABASE", threshold=3, severity="P1")
    slow = rule(id="slow", metric="p95_duration_ms", threshold=2000, severity="P3")
    alerts = evaluate(stats, [slow, db])
    assert [a.rule.id for a in alerts] == ["db", "slow"]  # sorted by severity
    assert alerts[0].summary == "3 DATABASE errors (threshold 3)"
    assert alerts[1].summary == "p95 latency 3000 ms (threshold 2000 ms)"


def test_symptom_alerts_are_suppressed_by_root_cause():
    stats = build_stats([req(503)] * 20 + [err()] * 5, START, 5)
    db = rule(id="database_errors", metric="category_count", category="DATABASE", threshold=3, severity="P1")
    five_xx = rule(id="server_error_rate", suppressed_by=("database_errors",))
    assert [a.rule.id for a in evaluate(stats, [db, five_xx])] == ["database_errors"]
    # Without the root cause firing, the 5xx alert is raised.
    assert [a.rule.id for a in evaluate(stats, [five_xx])] == ["server_error_rate"]
