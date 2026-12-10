"""Database tables."""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class IncidentStatus(str, Enum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(100), index=True)  # rule id; used to group repeats
    title: Mapped[str] = mapped_column(String(200))
    severity: Mapped[str] = mapped_column(String(2), index=True)
    status: Mapped[str] = mapped_column(String(20), default=IncidentStatus.OPEN.value, index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    runbook: Mapped[str | None] = mapped_column(String(20), nullable=True)
    assignee: Mapped[str | None] = mapped_column(String(100), nullable=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    first_seen: Mapped[datetime] = mapped_column(DateTime)   # log time of the first triggering window
    last_seen: Mapped[datetime] = mapped_column(DateTime)    # log time of the latest triggering window
    opened_at: Mapped[datetime] = mapped_column(DateTime)    # wall-clock time the incident was created
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[str] = mapped_column(Text, default="")   # sample log lines

    alerts: Mapped[list["AlertRecord"]] = relationship(back_populates="incident", order_by="AlertRecord.window_start")

    @property
    def key(self) -> str:
        return f"INC-{self.id:06d}"


class AlertRecord(Base):
    """One rule firing for one window. Unique per (rule, window) so re-scans never double count."""

    __tablename__ = "alerts"
    __table_args__ = (UniqueConstraint("rule_id", "window_start", name="uq_alert_rule_window"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[str] = mapped_column(String(100))
    window_start: Mapped[datetime] = mapped_column(DateTime)
    value: Mapped[float] = mapped_column(Float)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"))
    incident: Mapped[Incident] = relationship(back_populates="alerts")


class LogEvent(Base):
    """A classified log event, kept for trend charts and window re-evaluation."""

    __tablename__ = "log_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, index=True)
    kind: Mapped[str] = mapped_column(String(10))
    category: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    exception: Mapped[str | None] = mapped_column(String(300), nullable=True)
    raw: Mapped[str] = mapped_column(Text, default="")


class ScanState(Base):
    """Checkpoint per log source: byte offset for files, last event timestamp (ms) for CloudWatch."""

    __tablename__ = "scan_state"

    path: Mapped[str] = mapped_column(String(500), primary_key=True)
    offset: Mapped[int] = mapped_column(BigInteger, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
