from datetime import datetime

import boto3
from botocore.stub import Stubber
from fastapi.testclient import TestClient

from app import incidents as svc
from app.config import Settings
from app.main import create_app
from app.sources.cloudwatch import CloudWatchLogSource
from tests.conftest import RULES, access, error

GROUP = "/ecs/claims-api"


def stubbed_source():
    client = boto3.client("logs", region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test")
    return CloudWatchLogSource(GROUP, client=client), Stubber(client)


def ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def db_error_event(second: int, ts_ms: int, with_trace: bool = False) -> dict:
    message = error(f"2026-11-27T09:01:{second:02d}.000", "DATABASE_UNAVAILABLE", 503)
    if with_trace:
        message += "\norg.springframework.transaction.CannotCreateTransactionException: boom\n\tat x.y(Z.java:1)"
    return {"logStreamName": "api/claims/abc", "timestamp": ts_ms, "message": message,
            "ingestionTime": ts_ms, "eventId": str(ts_ms)}


def test_fetch_follows_pagination():
    source, stub = stubbed_source()
    stub.add_response("filter_log_events",
                      {"events": [db_error_event(1, 1000, with_trace=True)], "nextToken": "page2"},
                      {"logGroupName": GROUP, "startTime": 500, "interleaved": True})
    stub.add_response("filter_log_events",
                      {"events": [db_error_event(2, 2000)]},
                      {"logGroupName": GROUP, "startTime": 500, "interleaved": True, "nextToken": "page2"})
    with stub:
        batch = source.fetch_since(500)
    assert batch.events == 2
    assert batch.last_timestamp_ms == 2000
    assert len(batch.lines) == 4  # multi-line event split back into lines
    stub.assert_no_pending_responses()


def test_scan_uses_and_advances_checkpoint(monitor, session_factory, clock):
    source, stub = stubbed_source()
    first_start = ms(clock()) - 15 * 60 * 1000  # first scan: look back 15 minutes
    events = [db_error_event(i, 10_000 + i) for i in range(4)]
    stub.add_response("filter_log_events", {"events": events},
                      {"logGroupName": GROUP, "startTime": first_start, "interleaved": True})
    stub.add_response("filter_log_events", {"events": []},
                      {"logGroupName": GROUP, "startTime": 10_004, "interleaved": True})
    with stub:
        result = monitor.scan_cloudwatch(source, lookback_minutes=15)
        assert result.incidents_opened == ["INC-000001"]
        again = monitor.scan_cloudwatch(source)  # resumes after the last event (10_003 + 1)
        assert again.events == 0
    with session_factory() as s:
        assert svc.list_incidents(s)[0].fingerprint == "database_errors"


def test_scan_cloudwatch_api(clock):
    source, stub = stubbed_source()
    stub.add_response("filter_log_events", {"events": [
        {"logStreamName": "s", "timestamp": 1, "message": access("2026-11-27T09:00:00.000"), "eventId": "1"}]})
    settings = Settings(database_url="sqlite://", rules_path=str(RULES), cloudwatch_log_group=GROUP)
    with stub, TestClient(create_app(settings, start_background=False, clock=clock, cloudwatch=source)) as c:
        assert c.post("/api/scan/cloudwatch").json()["events"] == 1


def test_scan_cloudwatch_needs_configuration(clock):
    settings = Settings(database_url="sqlite://", rules_path=str(RULES))
    with TestClient(create_app(settings, start_background=False, clock=clock)) as c:
        assert c.post("/api/scan/cloudwatch").status_code == 400
