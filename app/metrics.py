"""Prometheus metrics exposed by the monitor itself at /metrics."""
from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram


class MonitorMetrics:
    """One registry per app instance (keeps tests isolated)."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.events_ingested = Counter("monitor_log_events_ingested_total", "Classified log events stored",
                                       ["kind"], registry=self.registry)
        self.alerts = Counter("monitor_alerts_total", "Rule firings (one per rule per window)",
                              ["rule", "severity"], registry=self.registry)
        self.incidents_opened = Counter("monitor_incidents_opened_total", "Incidents opened",
                                        ["severity"], registry=self.registry)
        self.notifications = Counter("monitor_notifications_sent_total", "Alerts sent to Slack/console",
                                     registry=self.registry)
        self.scan_duration = Histogram("monitor_scan_duration_seconds", "Time to scan a log source",
                                       ["source"], registry=self.registry,
                                       buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10))
        self.health_up = Gauge("monitor_target_health_up", "1 if the monitored app's health check passed",
                               registry=self.registry)
        self.incidents_open = Gauge("monitor_incidents_open", "Open or acknowledged incidents",
                                    ["severity"], registry=self.registry)
        self.mttr_minutes = Gauge("monitor_mttr_minutes", "Mean time to resolve (minutes)", registry=self.registry)
