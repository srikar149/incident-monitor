"""Polls the application's health endpoint (Spring Boot Actuator)."""
from __future__ import annotations

from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class HealthResult:
    up: bool
    detail: str


def check_health(url: str, client: httpx.Client | None = None, timeout: float = 3.0) -> HealthResult:
    try:
        c = client or httpx.Client(timeout=timeout)
        response = c.get(url)
    except httpx.HTTPError as exc:
        return HealthResult(False, f"unreachable: {exc.__class__.__name__}")
    if response.status_code != 200:
        return HealthResult(False, f"HTTP {response.status_code}")
    try:
        status = response.json().get("status")
    except ValueError:
        return HealthResult(False, "invalid JSON in health response")
    return HealthResult(status == "UP", f"status {status}")
