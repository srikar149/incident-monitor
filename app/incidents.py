"""Incident lifecycle: open (with de-duplication), acknowledge, resolve, and support metrics."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .detector import SEVERITY_RANK, Alert
from .models import AlertRecord, Incident, IncidentStatus

ACTIVE = (IncidentStatus.OPEN.value, IncidentStatus.ACKNOWLEDGED.value)


class IncidentNotFound(Exception):
    pass


class InvalidIncidentState(Exception):
    pass


@dataclass
class AlertOutcome:
    incident: Incident
    created: bool
    escalated: bool


def record_alert(session: Session, alert: Alert, evidence: list[str], now: datetime,
                 grouping_minutes: int = 30) -> AlertOutcome | None:
    """Attach an alert to an active incident for the same rule, or open a new incident.

    Alerts are grouped into the same incident while it is active and the new window is within
    ``grouping_minutes`` of the incident's last sighting; a later recurrence opens a fresh incident.
    Returns None if this (rule, window) was already recorded, so re-scanning the same logs is safe.
    """
    rule = alert.rule
    already = session.scalar(select(AlertRecord.id).where(
        AlertRecord.rule_id == rule.id, AlertRecord.window_start == alert.window_start))
    if already is not None:
        return None

    incident = session.scalar(
        select(Incident)
        .where(Incident.fingerprint == rule.id, Incident.status.in_(ACTIVE))
        .order_by(Incident.id.desc())
    )
    if incident is not None and alert.window_start - incident.last_seen > timedelta(minutes=grouping_minutes):
        incident = None  # same symptom, but long after the last sighting: treat as a new incident
    created = escalated = False
    if incident is None:
        incident = Incident(
            fingerprint=rule.id,
            title=rule.title,
            severity=rule.severity,
            status=IncidentStatus.OPEN.value,
            summary=alert.summary,
            runbook=rule.runbook,
            occurrences=1,
            first_seen=alert.window_start,
            last_seen=alert.window_start,
            opened_at=now,
            evidence="\n".join(evidence[:5]),
        )
        session.add(incident)
        created = True
    else:
        incident.occurrences += 1
        incident.first_seen = min(incident.first_seen, alert.window_start)
        incident.last_seen = max(incident.last_seen, alert.window_start)
        incident.summary = alert.summary
        if SEVERITY_RANK[rule.severity] < SEVERITY_RANK[incident.severity]:
            incident.severity = rule.severity
            escalated = True

    session.flush()
    session.add(AlertRecord(rule_id=rule.id, window_start=alert.window_start, value=alert.value,
                            incident_id=incident.id))
    session.flush()
    return AlertOutcome(incident=incident, created=created, escalated=escalated)


def get_incident(session: Session, incident_id: int) -> Incident:
    incident = session.get(Incident, incident_id)
    if incident is None:
        raise IncidentNotFound(f"Incident {incident_id} not found")
    return incident


def list_incidents(session: Session, status: str | None = None, severity: str | None = None) -> list[Incident]:
    query = select(Incident)
    if status:
        query = query.where(Incident.status == status)
    if severity:
        query = query.where(Incident.severity == severity)
    incidents = list(session.scalars(query))
    # Active first, then most severe, then newest.
    return sorted(incidents, key=lambda i: (i.status == IncidentStatus.RESOLVED.value,
                                             SEVERITY_RANK.get(i.severity, 9), -i.id))


def acknowledge(session: Session, incident_id: int, assignee: str, now: datetime) -> Incident:
    incident = get_incident(session, incident_id)
    if incident.status != IncidentStatus.OPEN.value:
        raise InvalidIncidentState(f"{incident.key} is {incident.status}; only OPEN incidents can be acknowledged")
    incident.status = IncidentStatus.ACKNOWLEDGED.value
    incident.assignee = assignee
    incident.acknowledged_at = now
    session.flush()
    return incident


def resolve(session: Session, incident_id: int, root_cause: str, resolution: str, now: datetime,
            assignee: str | None = None) -> Incident:
    incident = get_incident(session, incident_id)
    if incident.status == IncidentStatus.RESOLVED.value:
        raise InvalidIncidentState(f"{incident.key} is already resolved")
    if incident.acknowledged_at is None:
        incident.acknowledged_at = now
    if assignee:
        incident.assignee = assignee
    incident.status = IncidentStatus.RESOLVED.value
    incident.root_cause = root_cause
    incident.resolution = resolution
    incident.resolved_at = now
    session.flush()
    return incident


def _avg_minutes(deltas: list[float]) -> float | None:
    return round(sum(deltas) / len(deltas) / 60, 1) if deltas else None


def support_metrics(session: Session, since: datetime | None = None) -> dict:
    """Mean time to acknowledge / resolve and open-incident counts."""
    incidents = list(session.scalars(select(Incident)))
    if since is not None:
        incidents = [i for i in incidents if i.opened_at >= since]
    resolved = [i for i in incidents if i.resolved_at is not None]
    acked = [i for i in incidents if i.acknowledged_at is not None]
    open_by_severity = Counter(i.severity for i in incidents if i.status in ACTIVE)
    return {
        "total_incidents": len(incidents),
        "open_incidents": sum(open_by_severity.values()),
        "open_by_severity": {s: open_by_severity.get(s, 0) for s in ("P1", "P2", "P3", "P4")},
        "resolved_incidents": len(resolved),
        "mtta_minutes": _avg_minutes([(i.acknowledged_at - i.opened_at).total_seconds() for i in acked]),
        "mttr_minutes": _avg_minutes([(i.resolved_at - i.opened_at).total_seconds() for i in resolved]),
    }

