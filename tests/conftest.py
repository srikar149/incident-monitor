from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.db import make_engine, make_session_factory
from app.monitor import Monitor
from app.notifier import Notifier
from app.rules import load_rules

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_LOG = ROOT / "sample_logs" / "claims-app-sample.log"
RULES = ROOT / "rules.yaml"


class FakeClock:
    """Controllable 'now' so MTTA/MTTR and grouping are deterministic."""

    def __init__(self, start: datetime = datetime(2026, 11, 27, 12, 0, 0)):
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


def access(ts: str, status: int = 200, duration: int = 20, path: str = "/api/claims", user: str = "customer1",
           method: str = "GET") -> str:
    return (f"{ts} INFO  [http-nio-8080-exec-1] c.s.c.config.RequestLoggingFilter - requestId=abcd1234 "
            f"method={method} path={path} status={status} durationMs={duration} user={user}")


def error(ts: str, code: str, status: int, path: str = "/api/claims", message: str = "boom",
          level: str = "ERROR") -> str:
    return (f"{ts} {level:<5} [http-nio-8080-exec-2] c.s.c.exception.GlobalExceptionHandler - "
            f'errorCode={code} status={status} path={path} message="{message}"')


@pytest.fixture(autouse=True)
def quiet_logs():
    logging.disable(logging.CRITICAL)
    yield
    logging.disable(logging.NOTSET)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def ruleset():
    return load_rules(RULES)


@pytest.fixture
def session_factory():
    return make_session_factory(make_engine("sqlite://"))


@pytest.fixture
def notifier() -> Notifier:
    return Notifier(None, ["P1", "P2"])


@pytest.fixture
def monitor(session_factory, ruleset, notifier, clock) -> Monitor:
    return Monitor(session_factory, ruleset, notifier, clock=clock)


@pytest.fixture
def sample_lines() -> list[str]:
    return SAMPLE_LOG.read_text(encoding="utf-8").splitlines()
