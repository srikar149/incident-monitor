from datetime import datetime

import httpx

from app.health import check_health
from app.models import Incident
from app.notifier import Notifier, format_message


def incident(severity="P1"):
    i = Incident(fingerprint="database_errors", title="Database connectivity failure", severity=severity,
                 status="OPEN", summary="44 DATABASE errors (threshold 3)", runbook="RB-001", occurrences=1,
                 first_seen=datetime(2026, 11, 27, 9, 20), last_seen=datetime(2026, 11, 27, 9, 20),
                 opened_at=datetime(2026, 11, 27, 9, 21), evidence="")
    i.id = 7
    return i


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_message_format():
    text = format_message(incident())
    assert text.startswith(":red_circle: INC-000007 opened P1: Database connectivity failure")
    assert "runbook RB-001" in text
    assert "escalated to P1" in format_message(incident(), escalated=True)


def test_low_severity_is_not_sent():
    n = Notifier(None, ["P1", "P2"])
    assert n.notify(incident("P3")) is False
    assert n.sent == []


def test_without_webhook_alert_is_recorded():
    n = Notifier(None, ["P1"])
    assert n.notify(incident()) is True
    assert len(n.sent) == 1


def test_posts_to_slack_webhook():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = request.read().decode()
        return httpx.Response(200)

    n = Notifier("https://hooks.slack.test/T000/B000", ["P1"], client=client(handler))
    assert n.notify(incident()) is True
    assert seen["url"] == "https://hooks.slack.test/T000/B000"
    assert "INC-000007" in seen["body"]


def test_webhook_failure_does_not_raise():
    n = Notifier("https://hooks.slack.test/x", ["P1"], client=client(lambda r: httpx.Response(500)))
    assert n.notify(incident()) is False


def test_health_up():
    r = check_health("http://app/actuator/health", client(lambda r: httpx.Response(200, json={"status": "UP"})))
    assert r.up and r.detail == "status UP"


def test_health_down_status():
    r = check_health("http://app/actuator/health", client(lambda r: httpx.Response(200, json={"status": "DOWN"})))
    assert not r.up


def test_health_http_error():
    r = check_health("http://app/actuator/health", client(lambda r: httpx.Response(503)))
    assert (r.up, r.detail) == (False, "HTTP 503")


def test_health_unreachable():
    def boom(request):
        raise httpx.ConnectError("refused", request=request)
    r = check_health("http://app/actuator/health", client(boom))
    assert not r.up and r.detail.startswith("unreachable")


def test_health_invalid_json():
    r = check_health("http://app/actuator/health", client(lambda r: httpx.Response(200, text="<html>")))
    assert not r.up and "invalid JSON" in r.detail
