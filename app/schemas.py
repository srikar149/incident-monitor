"""API request/response models."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    title: str
    severity: str
    status: str
    summary: str
    runbook: str | None
    assignee: str | None
    occurrences: int
    first_seen: datetime
    last_seen: datetime
    opened_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    root_cause: str | None
    resolution: str | None
    evidence: list[str]

    @classmethod
    def from_model(cls, incident) -> "IncidentOut":
        data = {name: getattr(incident, name) for name in cls.model_fields if name != "evidence"}
        data["evidence"] = [line for line in (incident.evidence or "").splitlines() if line]
        return cls(**data)


class IngestRequest(BaseModel):
    lines: list[str] = Field(..., min_length=1, max_length=100_000)


class IngestResponse(BaseModel):
    entries: int
    events: int
    alerts: int
    incidents_opened: list[str]
    incidents_updated: list[str]


class AcknowledgeRequest(BaseModel):
    assignee: str = Field(..., min_length=1, max_length=100)


class ResolveRequest(BaseModel):
    root_cause: str = Field(..., min_length=5, max_length=5000)
    resolution: str = Field(..., min_length=5, max_length=5000)
    assignee: str | None = Field(default=None, max_length=100)


class TrendPoint(BaseModel):
    window_start: datetime
    requests: int
    errors_5xx: int
    errors_4xx: int
    p95_ms: int | None
