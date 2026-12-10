"""Window statistics and rule evaluation. Pure functions: easy to unit test."""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Iterable

from .classifier import Event, EventKind
from .rules import Rule

SEVERITY_RANK = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}


def window_start(ts: datetime, window_minutes: int) -> datetime:
    """Floor a timestamp to the start of its tumbling window."""
    minutes = (ts.hour * 60 + ts.minute) // window_minutes * window_minutes
    return ts.replace(hour=minutes // 60, minute=minutes % 60, second=0, microsecond=0)


def percentile(values: list[int], pct: float) -> int | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


@dataclass
class WindowStats:
    start: datetime
    end: datetime
    requests: int = 0
    status_counts: Counter = field(default_factory=Counter)
    category_counts: Counter = field(default_factory=Counter)
    durations: list[int] = field(default_factory=list)

    @property
    def p95_ms(self) -> int | None:
        return percentile(self.durations, 95)

    def status_in_range(self, lo: int, hi: int) -> int:
        return sum(n for status, n in self.status_counts.items() if lo <= status <= hi)

    def status_matching(self, rule: Rule) -> int:
        return sum(n for status, n in self.status_counts.items() if rule.matches_status(status))

    @property
    def errors_5xx(self) -> int:
        return self.status_in_range(500, 599)

    @property
    def errors_4xx(self) -> int:
        return self.status_in_range(400, 499)


def build_stats(events: Iterable[Event], start: datetime, window_minutes: int) -> WindowStats:
    stats = WindowStats(start=start, end=start + timedelta(minutes=window_minutes))
    for e in events:
        if e.kind is EventKind.REQUEST:
            stats.requests += 1
            if e.status is not None:
                stats.status_counts[e.status] += 1
            if e.duration_ms is not None:
                stats.durations.append(e.duration_ms)
        elif e.category is not None:
            stats.category_counts[e.category.value] += 1
    return stats


@dataclass(frozen=True)
class Alert:
    rule: Rule
    window_start: datetime
    window_end: datetime
    value: float

    @property
    def summary(self) -> str:
        r = self.rule
        if r.metric == "status_rate":
            excluded = f" excluding {', '.join(map(str, r.exclude_statuses))}" if r.exclude_statuses else ""
            return (f"{self.value:.1%} of requests returned {r.status_label}{excluded} "
                    f"(threshold {r.threshold:.0%})")
        if r.metric == "p95_duration_ms":
            return f"p95 latency {self.value:.0f} ms (threshold {r.threshold:.0f} ms)"
        if r.metric == "status_count":
            return f"{self.value:.0f} responses with status {r.status_label} (threshold {r.threshold:.0f})"
        return f"{self.value:.0f} {r.category} errors (threshold {r.threshold:.0f})"


def measure(rule: Rule, stats: WindowStats) -> float | None:
    """Return the rule's metric for this window, or None if there is not enough traffic to judge."""
    if rule.metric == "category_count":
        return float(stats.category_counts.get(rule.category, 0))
    if rule.metric == "status_count":
        return float(stats.status_matching(rule))
    if stats.requests < max(rule.min_requests, 1):
        return None
    if rule.metric == "status_rate":
        return stats.status_matching(rule) / stats.requests
    if rule.metric == "p95_duration_ms":
        p95 = stats.p95_ms
        return float(p95) if p95 is not None else None
    return None


def evaluate(stats: WindowStats, rules: Iterable[Rule]) -> list[Alert]:
    """Return alerts for every rule over its threshold, minus alerts suppressed by a root-cause rule.

    Example: during a database outage most requests fail with 503, so the 5xx-rate rule also fires.
    Because server_error_rate lists database_errors in suppressed_by, only the P1 database incident is raised.
    """
    fired = []
    for rule in rules:
        value = measure(rule, stats)
        if value is not None and value >= rule.threshold:
            fired.append(Alert(rule=rule, window_start=stats.start, window_end=stats.end, value=value))
    fired_ids = {a.rule.id for a in fired}
    alerts = [a for a in fired if not fired_ids.intersection(a.rule.suppressed_by)]
    return sorted(alerts, key=lambda a: SEVERITY_RANK[a.rule.severity])
