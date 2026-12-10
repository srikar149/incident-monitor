"""Sends alerts for new or escalated incidents to Slack (or stdout when no webhook is configured)."""
from __future__ import annotations

import logging

import httpx

from .models import Incident

log = logging.getLogger("incident_monitor.notifier")

SEVERITY_EMOJI = {"P1": ":red_circle:", "P2": ":large_orange_circle:", "P3": ":large_yellow_circle:", "P4": ":white_circle:"}


def format_message(incident: Incident, escalated: bool = False) -> str:
    verb = "escalated to" if escalated else "opened"
    runbook = f" · runbook {incident.runbook}" if incident.runbook else ""
    return (f"{SEVERITY_EMOJI.get(incident.severity, '')} {incident.key} {verb} {incident.severity}: "
            f"{incident.title}\n{incident.summary}{runbook}")


class Notifier:
    def __init__(self, webhook_url: str | None, severities: list[str], client: httpx.Client | None = None):
        self.webhook_url = webhook_url
        self.severities = set(severities)
        self._client = client
        self.sent: list[str] = []  # in-memory record, useful for tests and the dashboard

    def should_notify(self, incident: Incident) -> bool:
        return incident.severity in self.severities

    def notify(self, incident: Incident, escalated: bool = False) -> bool:
        if not self.should_notify(incident):
            return False
        text = format_message(incident, escalated)
        self.sent.append(text)
        if not self.webhook_url:
            log.warning("ALERT %s", text.replace("\n", " | "))
            return True
        try:
            client = self._client or httpx.Client(timeout=5)
            response = client.post(self.webhook_url, json={"text": text})
            response.raise_for_status()
            return True
        except httpx.HTTPError as exc:  # never let alerting failures break monitoring
            log.error("Failed to send Slack alert for %s: %s", incident.key, exc)
            return False
