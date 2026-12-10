"""Ties everything together: read logs -> classify -> store -> evaluate windows -> open incidents -> notify."""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Iterable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from . import incidents as incident_service
from .classifier import Category, Event, EventKind, classify
from .detector import Alert, build_stats, evaluate, window_start
from .health import HealthResult, check_health
from .metrics import MonitorMetrics
from .models import LogEvent, ScanState
from .notifier import Notifier
from .parser import parse_lines
from .probe import MetricAlert, fetch_metrics_text, measure as measure_metric, sample_values
from .rules import Rule, RuleSet
from .sources.cloudwatch import CloudWatchLogSource

log = logging.getLogger("incident_monitor")

SERVICE_DOWN_RULE = Rule(
    id="service_down", title="Service health check failing", severity="P1",
    metric="category_count", category="HEALTH", threshold=1, runbook="RB-005",
)


@dataclass
class IngestResult:
    entries: int = 0
    events: int = 0
    alerts: int = 0
    incidents_opened: list[str] = field(default_factory=list)
    incidents_updated: list[str] = field(default_factory=list)

    def merge(self, other: "IngestResult") -> None:
        self.entries += other.entries
        self.events += other.events
        self.alerts += other.alerts
        self.incidents_opened += other.incidents_opened
        self.incidents_updated += other.incidents_updated


def _to_row(e: Event) -> LogEvent:
    return LogEvent(timestamp=e.timestamp, kind=e.kind.value, category=e.category.value if e.category else None,
                    status=e.status, duration_ms=e.duration_ms, path=(e.path or "")[:300] or None,
                    error_code=e.error_code, exception=(e.exception or "")[:300] or None, raw=e.raw[:4000])


def _to_event(row: LogEvent) -> Event:
    return Event(timestamp=row.timestamp, kind=EventKind(row.kind),
                 category=Category(row.category) if row.category else None, status=row.status,
                 duration_ms=row.duration_ms, path=row.path, error_code=row.error_code,
                 exception=row.exception, raw=row.raw)


def evidence_for(rule: Rule, events: list[Event], limit: int = 5) -> list[str]:
    """Pick the log lines that best explain why a rule fired."""
    if rule.metric == "category_count":
        picked = [e for e in events if e.kind is EventKind.ERROR and e.category and e.category.value == rule.category]
    elif rule.metric in ("status_rate", "status_count"):
        picked = [e for e in events if e.kind is EventKind.REQUEST and rule.matches_status(e.status)]
    else:  # latency: show the slowest requests
        picked = sorted((e for e in events if e.duration_ms is not None), key=lambda e: -e.duration_ms)
    return [e.raw.splitlines()[0] if e.raw else "" for e in picked[:limit]]


class Monitor:
    def __init__(self, session_factory: sessionmaker, ruleset: RuleSet, notifier: Notifier,
                 clock: Callable[[], datetime] = datetime.now, health_failure_threshold: int = 2,
                 metrics: MonitorMetrics | None = None):
        self.session_factory = session_factory
        self.ruleset = ruleset
        self.notifier = notifier
        self.clock = clock
        self.health_failure_threshold = health_failure_threshold
        self.consecutive_health_failures = 0
        self.last_health: HealthResult | None = None
        self.metrics = metrics or MonitorMetrics()
        self.metric_breaches: dict[str, int] = {}
        self.last_probe: dict[str, float | None] = {}

    # ------------------------------------------------------------------ log ingestion

    def ingest_lines(self, lines: Iterable[str]) -> IngestResult:
        result = IngestResult()
        events: list[Event] = []
        for entry in parse_lines(lines):
            result.entries += 1
            event = classify(entry)
            if event is not None:
                events.append(event)
        result.events = len(events)
        if not events:
            return result
        for e in events:
            self.metrics.events_ingested.labels(kind=e.kind.value).inc()

        w = self.ruleset.window_minutes
        touched = sorted({window_start(e.timestamp, w) for e in events})
        with self.session_factory.begin() as session:
            session.add_all(_to_row(e) for e in events)
            session.flush()
            for start in touched:
                window_events = self._events_in_window(session, start, start + timedelta(minutes=w))
                stats = build_stats(window_events, start, w)
                for alert in evaluate(stats, self.ruleset.rules):
                    self._handle_alert(session, alert, evidence_for(alert.rule, window_events), result)
        return result

    def scan_file(self, path: str) -> IngestResult:
        """Read only the new, complete lines of a log file since the last scan. Handles rotation."""
        with self.metrics.scan_duration.labels(source="file").time():
            return self._scan_file(path)

    def _scan_file(self, path: str) -> IngestResult:
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        size = os.path.getsize(path)
        with self.session_factory.begin() as session:
            state = session.get(ScanState, path)
            offset = state.offset if state else 0
        if size < offset:  # file was rotated or truncated
            log.info("Log file %s shrank (%s < %s); reading from the start", path, size, offset)
            offset = 0

        with open(path, "rb") as fh:
            fh.seek(offset)
            chunk = fh.read()
        last_newline = chunk.rfind(b"\n")
        if last_newline == -1:
            return IngestResult()
        complete = chunk[: last_newline + 1]
        new_offset = offset + len(complete)

        result = self.ingest_lines(complete.decode("utf-8", errors="replace").splitlines())
        with self.session_factory.begin() as session:
            state = session.get(ScanState, path)
            if state is None:
                session.add(ScanState(path=path, offset=new_offset, updated_at=self.clock()))
            else:
                state.offset = new_offset
                state.updated_at = self.clock()
        return result

    def scan_cloudwatch(self, source: CloudWatchLogSource, lookback_minutes: int = 15) -> IngestResult:
        """Read CloudWatch events newer than the stored checkpoint (first run: the last N minutes)."""
        started = time.perf_counter()
        key = source.checkpoint_key
        with self.session_factory.begin() as session:
            state = session.get(ScanState, key)
            last_ms = state.offset if state else None
        start_ms = last_ms + 1 if last_ms else int((self.clock() - timedelta(minutes=lookback_minutes)).timestamp() * 1000)

        batch = source.fetch_since(start_ms)
        result = self.ingest_lines(batch.lines) if batch.lines else IngestResult()
        if batch.last_timestamp_ms is not None:
            with self.session_factory.begin() as session:
                state = session.get(ScanState, key)
                if state is None:
                    session.add(ScanState(path=key, offset=batch.last_timestamp_ms, updated_at=self.clock()))
                else:
                    state.offset = max(state.offset, batch.last_timestamp_ms)
                    state.updated_at = self.clock()
        self.metrics.scan_duration.labels(source="cloudwatch").observe(time.perf_counter() - started)
        return result

    # ------------------------------------------------------------------ metrics probe

    def run_metrics_probe(self, url: str, fetch: Callable[[str], str] = fetch_metrics_text) -> IngestResult:
        """Scrape the app's Prometheus endpoint and evaluate metric_rules.

        A rule alerts only after breaching on ``for_checks`` consecutive probes, which filters out spikes.
        """
        result = IngestResult()
        if not self.ruleset.metric_rules:
            return result
        try:
            samples = sample_values(fetch(url))
        except Exception as exc:  # unreachable app is the health check's job; don't double-report
            log.warning("Metrics probe failed: %s", exc)
            return result

        now = self.clock()
        start = window_start(now, self.ruleset.window_minutes)
        end = start + timedelta(minutes=self.ruleset.window_minutes)
        for rule in self.ruleset.metric_rules:
            value = measure_metric(rule, samples)
            self.last_probe[rule.id] = value
            if value is None or value < rule.threshold:
                self.metric_breaches[rule.id] = 0
                continue
            self.metric_breaches[rule.id] = self.metric_breaches.get(rule.id, 0) + 1
            if self.metric_breaches[rule.id] >= rule.for_checks:
                alert = MetricAlert(rule=rule, window_start=start, window_end=end, value=value)
                evidence = [f"{now.isoformat(timespec='seconds')} {url} {rule.metric}={value:g} "
                            f"(breached {self.metric_breaches[rule.id]} consecutive checks)"]
                with self.session_factory.begin() as session:
                    self._handle_alert(session, alert, evidence, result)
        return result

    # ------------------------------------------------------------------ health checks

    def run_health_check(self, url: str, checker: Callable[[str], HealthResult] = check_health) -> IngestResult:
        result = IngestResult()
        health = checker(url)
        self.last_health = health
        self.metrics.health_up.set(1 if health.up else 0)
        if health.up:
            self.consecutive_health_failures = 0
            return result
        self.consecutive_health_failures += 1
        log.warning("Health check failed (%s in a row): %s", self.consecutive_health_failures, health.detail)
        if self.consecutive_health_failures >= self.health_failure_threshold:
            now = self.clock()
            start = window_start(now, self.ruleset.window_minutes)
            alert = Alert(rule=SERVICE_DOWN_RULE, window_start=start,
                          window_end=start + timedelta(minutes=self.ruleset.window_minutes),
                          value=float(self.consecutive_health_failures))
            evidence = [f"{now.isoformat(timespec='seconds')} health check {url} -> {health.detail}"]
            with self.session_factory.begin() as session:
                self._handle_alert(session, alert, evidence, result)
        return result

    # ------------------------------------------------------------------ housekeeping

    def purge_old_events(self, retention_days: int) -> int:
        cutoff = self.clock() - timedelta(days=retention_days)
        with self.session_factory.begin() as session:
            res = session.execute(delete(LogEvent).where(LogEvent.timestamp < cutoff))
            return res.rowcount or 0

    # ------------------------------------------------------------------ internals

    @staticmethod
    def _events_in_window(session: Session, start: datetime, end: datetime) -> list[Event]:
        rows = session.scalars(select(LogEvent).where(LogEvent.timestamp >= start, LogEvent.timestamp < end))
        return [_to_event(r) for r in rows]

    def _handle_alert(self, session: Session, alert, evidence: list[str], result: IngestResult) -> None:
        outcome = incident_service.record_alert(session, alert, evidence, self.clock(),
                                                 self.ruleset.incident_grouping_minutes)
        if outcome is None:
            return
        result.alerts += 1
        self.metrics.alerts.labels(rule=alert.rule.id, severity=alert.rule.severity).inc()
        key = outcome.incident.key
        if outcome.created:
            result.incidents_opened.append(key)
            self.metrics.incidents_opened.labels(severity=outcome.incident.severity).inc()
            log.warning("Opened %s [%s] %s", key, outcome.incident.severity, outcome.incident.title)
            if self.notifier.notify(outcome.incident):
                self.metrics.notifications.inc()
        else:
            if key not in result.incidents_updated:
                result.incidents_updated.append(key)
            if outcome.escalated and self.notifier.notify(outcome.incident, escalated=True):
                self.metrics.notifications.inc()
