import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.notifier import Notifier
from tests.conftest import RULES, SAMPLE_LOG, access


@pytest.fixture
def api(clock):
    settings = Settings(database_url="sqlite://", rules_path=str(RULES))
    app = create_app(settings, start_background=False, notifier=Notifier(None, ["P1", "P2"]), clock=clock)
    with TestClient(app) as c:
        yield c


def upload_sample(api):
    with SAMPLE_LOG.open("rb") as fh:
        return api.post("/api/ingest/file", files={"file": ("claims-app.log", fh, "text/plain")})


def test_upload_detects_incidents(api):
    r = upload_sample(api)
    assert r.status_code == 200
    body = r.json()
    assert body["entries"] > 1000
    assert len(body["incidents_opened"]) == 4


def test_list_filter_and_get(api):
    upload_sample(api)
    all_items = api.get("/api/incidents").json()
    assert [i["severity"] for i in all_items] == ["P1", "P2", "P3", "P3"]
    p1 = api.get("/api/incidents", params={"severity": "P1"}).json()
    assert len(p1) == 1 and p1[0]["title"] == "Database connectivity failure"
    detail = api.get(f"/api/incidents/{p1[0]['id']}").json()
    assert detail["key"].startswith("INC-")
    assert detail["evidence"] and "DATABASE_UNAVAILABLE" in detail["evidence"][0]
    assert api.get("/api/incidents", params={"severity": "P7"}).status_code == 422


def test_missing_incident_is_404(api):
    assert api.get("/api/incidents/999").status_code == 404
    assert api.post("/api/incidents/999/acknowledge", json={"assignee": "me"}).status_code == 404


def test_acknowledge_resolve_and_metrics(api, clock):
    upload_sample(api)
    inc_id = api.get("/api/incidents", params={"severity": "P1"}).json()[0]["id"]

    clock.advance(minutes=5)
    r = api.post(f"/api/incidents/{inc_id}/acknowledge", json={"assignee": "srikar"})
    assert r.status_code == 200 and r.json()["status"] == "ACKNOWLEDGED"
    assert api.post(f"/api/incidents/{inc_id}/acknowledge", json={"assignee": "x"}).status_code == 409

    clock.advance(minutes=40)
    r = api.post(f"/api/incidents/{inc_id}/resolve",
                 json={"root_cause": "Connection pool exhausted by long transactions",
                       "resolution": "Restarted DB, raised pool size, added query timeout"})
    assert r.status_code == 200 and r.json()["status"] == "RESOLVED"
    assert api.post(f"/api/incidents/{inc_id}/resolve",
                    json={"root_cause": "again!", "resolution": "again!"}).status_code == 409

    m = api.get("/api/metrics").json()
    assert m["resolved_incidents"] == 1
    assert m["mtta_minutes"] == 5.0
    assert m["mttr_minutes"] == 45.0
    assert m["open_by_severity"]["P1"] == 0
    assert m["notifications_sent"] == 2


def test_resolve_validation(api):
    upload_sample(api)
    r = api.post("/api/incidents/1/resolve", json={"root_cause": "x", "resolution": ""})
    assert r.status_code == 422


def test_ingest_json_lines(api):
    r = api.post("/api/ingest", json={"lines": [access("2026-11-27T09:00:00.000")]})
    assert r.status_code == 200 and r.json()["events"] == 1
    assert api.post("/api/ingest", json={"lines": []}).status_code == 422


def test_trend(api):
    assert api.get("/api/metrics/trend").json() == []
    upload_sample(api)
    points = api.get("/api/metrics/trend", params={"windows": 36}).json()
    assert len(points) == 36
    worst = max(points, key=lambda p: p["errors_5xx"])
    assert worst["window_start"].startswith("2026-11-27T09:2")  # DB outage window


def test_scan_and_health_need_configuration(api):
    assert api.post("/api/scan").status_code == 400
    assert api.post("/api/health-check").status_code == 400


def test_scan_configured_file(clock, tmp_path):
    log = tmp_path / "claims-app.log"
    log.write_text(access("2026-11-27T09:00:00.000") + "\n")
    settings = Settings(database_url="sqlite://", rules_path=str(RULES), log_path=str(log))
    with TestClient(create_app(settings, start_background=False, clock=clock)) as c:
        assert c.post("/api/scan").json()["entries"] == 1
        log.unlink()
        assert c.post("/api/scan").status_code == 404


def test_dashboard_and_own_health(api):
    page = api.get("/")
    assert page.status_code == 200
    assert "Incident Monitor" in page.text
    assert api.get("/health").json() == {"status": "UP"}


def test_load_sample_endpoint_is_idempotent(api):
    first = api.post("/api/demo/sample").json()
    assert len(first["incidents_opened"]) == 4
    again = api.post("/api/demo/sample").json()
    assert again["alerts"] == 0 and again["incidents_opened"] == []


def test_rules_endpoint_describes_every_rule(api):
    body = api.get("/api/rules").json()
    ids = [r["id"] for r in body["rules"]]
    assert ids[:5] == ["database_errors", "server_error_rate", "slow_responses", "auth_failures", "client_error_rate"]
    assert "db_pool_saturation" in ids and "service_down" in ids
    by_id = {r["id"]: r for r in body["rules"]}
    assert by_id["database_errors"]["condition"] == "3+ database errors in a 5-minute window"
    assert by_id["auth_failures"]["condition"] == "15+ responses with status 401/429"
    assert by_id["server_error_rate"]["suppressed_by"] == ["database_errors"]


def test_runbook_endpoint(api):
    rb = api.get("/api/runbooks/RB-001").json()
    assert rb["title"].startswith("RB-001")
    assert "## 1. Confirm" in rb["markdown"]
    assert api.get("/api/runbooks/RB-999").status_code == 404
    assert api.get("/api/runbooks/..%2F..%2Fetc%2Fpasswd").status_code == 404
    assert api.get("/api/runbooks/rb-001").status_code == 404


def test_dashboard_assets_are_served(api):
    page = api.get("/").text
    assert "/static/dashboard.css" in page and "/static/dashboard.js" in page
    for asset in ("/static/dashboard.css", "/static/dashboard.js", "/static/chart.umd.js",
                  "/static/fonts/barlow-latin-400-normal.woff2"):
        assert api.get(asset).status_code == 200, asset
