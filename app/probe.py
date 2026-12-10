"""Scrapes a Prometheus text endpoint (e.g. Spring Boot /actuator/prometheus) and evaluates metric rules."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import httpx
from prometheus_client.parser import text_string_to_metric_families

from .rules import MetricRule


@dataclass(frozen=True)
class MetricAlert:
    """Same shape as detector.Alert so incidents.record_alert can handle both."""

    rule: MetricRule
    window_start: datetime
    window_end: datetime
    value: float

    @property
    def summary(self) -> str:
        return f"{self.rule.metric} = {self.value:g} (threshold {self.rule.threshold:g})"


def fetch_metrics_text(url: str, client: httpx.Client | None = None, timeout: float = 3.0) -> str:
    c = client or httpx.Client(timeout=timeout)
    response = c.get(url)
    response.raise_for_status()
    return response.text


def sample_values(text: str) -> list[tuple[str, dict[str, str], float]]:
    out = []
    for family in text_string_to_metric_families(text):
        for sample in family.samples:
            out.append((sample.name, dict(sample.labels), float(sample.value)))
    return out


def _base(name: str) -> str:
    # The Prometheus parser may add or keep a "_total" suffix on counters; compare without it.
    return name[:-6] if name.endswith("_total") else name


def measure(rule: MetricRule, samples: list[tuple[str, dict[str, str], float]]) -> float | None:
    """Combine matching samples. None if the metric is absent (e.g. no DB pool yet)."""
    wanted = dict(rule.labels)
    target = _base(rule.metric)
    values = [v for name, labels, v in samples
              if _base(name) == target and all(labels.get(k) == val for k, val in wanted.items())]
    if not values:
        return None
    return sum(values) if rule.aggregate == "sum" else max(values)
