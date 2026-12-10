"""Runtime settings, read from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./monitor.db"
    log_path: str | None = None            # application log to tail, e.g. ../claims-management-system/logs/claims-app.log
    health_url: str | None = None          # e.g. http://localhost:8080/actuator/health
    metrics_url: str | None = None         # e.g. http://localhost:8080/actuator/prometheus
    cloudwatch_log_group: str | None = None  # e.g. /ecs/claims-api (logs read from CloudWatch instead of a file)
    cloudwatch_lookback_minutes: int = 15  # how far back to start on the very first CloudWatch scan
    scan_interval_seconds: int = 30
    rules_path: str = str(Path(__file__).resolve().parent.parent / "rules.yaml")
    slack_webhook_url: str | None = None
    notify_severities: list[str] = field(default_factory=lambda: ["P1", "P2"])
    event_retention_days: int = 7

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            database_url=env.get("MONITOR_DATABASE_URL", cls.database_url),
            log_path=env.get("MONITOR_LOG_PATH") or None,
            health_url=env.get("MONITOR_HEALTH_URL") or None,
            metrics_url=env.get("MONITOR_METRICS_URL") or None,
            cloudwatch_log_group=env.get("MONITOR_CLOUDWATCH_LOG_GROUP") or None,
            cloudwatch_lookback_minutes=int(env.get("MONITOR_CLOUDWATCH_LOOKBACK_MINUTES",
                                                    cls.cloudwatch_lookback_minutes)),
            scan_interval_seconds=int(env.get("MONITOR_SCAN_INTERVAL_SECONDS", cls.scan_interval_seconds)),
            rules_path=env.get("MONITOR_RULES_PATH", cls.rules_path),
            slack_webhook_url=env.get("SLACK_WEBHOOK_URL") or None,
            notify_severities=_csv(env.get("MONITOR_NOTIFY_SEVERITIES", "P1,P2")),
            event_retention_days=int(env.get("MONITOR_EVENT_RETENTION_DAYS", cls.event_retention_days)),
        )
