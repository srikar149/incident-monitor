"""Reads application logs from Amazon CloudWatch Logs (used when the app runs on ECS Fargate).

ECS ships each log record as one CloudWatch event. With ``awslogs-multiline-pattern`` set to the
timestamp prefix (see infra/terraform), a Java stack trace arrives as a single multi-line event, which
the parser then folds back into its log entry.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class CloudWatchBatch:
    lines: list[str]
    last_timestamp_ms: int | None
    events: int


class CloudWatchLogSource:
    def __init__(self, log_group: str, client: Any | None = None, max_pages: int = 20):
        self.log_group = log_group
        self.max_pages = max_pages
        if client is None:
            import boto3  # imported lazily so the tool runs without AWS libraries configured

            client = boto3.client("logs")
        self.client = client

    @property
    def checkpoint_key(self) -> str:
        return f"cloudwatch:{self.log_group}"

    def fetch_since(self, start_ms: int) -> CloudWatchBatch:
        """Return log lines from events with timestamp >= start_ms, oldest first."""
        lines: list[str] = []
        last_ts: int | None = None
        count = 0
        kwargs: dict[str, Any] = {"logGroupName": self.log_group, "startTime": start_ms, "interleaved": True}
        for _ in range(self.max_pages):
            response = self.client.filter_log_events(**kwargs)
            for event in response.get("events", []):
                count += 1
                lines.extend(event.get("message", "").splitlines())
                ts = event.get("timestamp")
                if ts is not None and (last_ts is None or ts > last_ts):
                    last_ts = ts
            token = response.get("nextToken")
            if not token:
                break
            kwargs["nextToken"] = token
        return CloudWatchBatch(lines=lines, last_timestamp_ms=last_ts, events=count)
