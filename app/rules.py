"""Detection rule definitions, loaded from rules.yaml."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

SEVERITIES = ("P1", "P2", "P3", "P4")
METRICS = ("category_count", "status_rate", "status_count", "p95_duration_ms")


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: str
    metric: str
    threshold: float
    runbook: str | None = None
    category: str | None = None
    status_min: int | None = None
    status_max: int | None = None
    min_requests: int = 0
    statuses: tuple[int, ...] = ()        # explicit status list, alternative to status_min/status_max
    exclude_statuses: tuple[int, ...] = ()
    suppressed_by: tuple[str, ...] = ()   # skip this alert when one of these rules fires in the same window

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"rule {self.id}: severity must be one of {SEVERITIES}")
        if self.metric not in METRICS:
            raise ValueError(f"rule {self.id}: metric must be one of {METRICS}")
        if self.metric == "category_count" and not self.category:
            raise ValueError(f"rule {self.id}: category_count needs 'category'")
        if self.metric in ("status_rate", "status_count") and not self.statuses \
                and (self.status_min is None or self.status_max is None):
            raise ValueError(f"rule {self.id}: {self.metric} needs 'statuses' or status_min and status_max")

    def matches_status(self, status: int | None) -> bool:
        if status is None or status in self.exclude_statuses:
            return False
        if self.statuses:
            return status in self.statuses
        return self.status_min <= status <= self.status_max

    @property
    def status_label(self) -> str:
        if self.statuses:
            return "/".join(map(str, self.statuses))
        return str(self.status_min) if self.status_min == self.status_max else f"{self.status_min}-{self.status_max}"


@dataclass(frozen=True)
class MetricRule:
    """Threshold on a Prometheus metric scraped from the application (e.g. Spring Boot /actuator/prometheus).

    Values of all samples named ``metric`` whose labels include ``labels`` are combined with ``aggregate``.
    The rule must breach on ``for_checks`` consecutive probes before it alerts (like Prometheus ``for:``).
    """

    id: str
    title: str
    severity: str
    metric: str
    threshold: float
    labels: tuple[tuple[str, str], ...] = ()
    aggregate: str = "sum"
    for_checks: int = 2
    runbook: str | None = None

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"metric rule {self.id}: severity must be one of {SEVERITIES}")
        if self.aggregate not in ("sum", "max"):
            raise ValueError(f"metric rule {self.id}: aggregate must be 'sum' or 'max'")
        if self.for_checks < 1:
            raise ValueError(f"metric rule {self.id}: for_checks must be >= 1")


@dataclass(frozen=True)
class RuleSet:
    window_minutes: int
    rules: tuple[Rule, ...]
    incident_grouping_minutes: int = 30
    metric_rules: tuple[MetricRule, ...] = ()


def load_rules(path: str | Path) -> RuleSet:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    rules = tuple(
        Rule(**{**r,
                "statuses": tuple(r.get("statuses", ())),
                "exclude_statuses": tuple(r.get("exclude_statuses", ())),
                "suppressed_by": tuple(r.get("suppressed_by", ()))})
        for r in data.get("rules", [])
    )
    ids = [r.id for r in rules]
    if len(ids) != len(set(ids)):
        raise ValueError("rule ids must be unique")
    for r in rules:
        unknown = set(r.suppressed_by) - set(ids)
        if unknown:
            raise ValueError(f"rule {r.id}: suppressed_by references unknown rules {sorted(unknown)}")
    window = int(data.get("window_minutes", 5))
    if window <= 0:
        raise ValueError("window_minutes must be positive")
    grouping = int(data.get("incident_grouping_minutes", 30))
    metric_rules = tuple(
        MetricRule(**{**m, "labels": tuple(sorted((m.get("labels") or {}).items()))})
        for m in data.get("metric_rules", [])
    )
    all_ids = ids + [m.id for m in metric_rules]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("rule ids must be unique across rules and metric_rules")
    return RuleSet(window_minutes=window, rules=rules, incident_grouping_minutes=grouping, metric_rules=metric_rules)
