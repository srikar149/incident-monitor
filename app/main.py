"""FastAPI application: REST API + dashboard."""
from __future__ import annotations

import asyncio
import logging
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from . import incidents as incident_service
from .classifier import EventKind
from .config import Settings
from .db import make_engine, make_session_factory
from .detector import build_stats, window_start
from .metrics import MonitorMetrics
from .models import IncidentStatus, LogEvent
from .monitor import Monitor, _to_event
from .notifier import Notifier
from .rules import load_rules
from .sources.cloudwatch import CloudWatchLogSource
from .schemas import (AcknowledgeRequest, IncidentOut, IngestRequest, IngestResponse, ResolveRequest,
                      TrendPoint)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
log = logging.getLogger("incident_monitor")

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
PROJECT_ROOT = Path(__file__).resolve().parent.parent
RUNBOOK_DIR = PROJECT_ROOT / "runbooks"
SAMPLE_LOG = PROJECT_ROOT / "sample_logs" / "claims-app-sample.log"
RUNBOOK_ID = re.compile(r"^RB-\d{3}$")


async def _background_loop(app: FastAPI) -> None:
    settings: Settings = app.state.settings
    monitor: Monitor = app.state.monitor
    cloudwatch: CloudWatchLogSource | None = getattr(app.state, "cloudwatch", None)
    while True:
        # Each step is isolated so one failing source never stops the others.
        steps = []
        if settings.log_path:
            steps.append(("file scan", lambda: monitor.scan_file(settings.log_path)))
        if cloudwatch is not None:
            steps.append(("cloudwatch scan",
                          lambda: monitor.scan_cloudwatch(cloudwatch, settings.cloudwatch_lookback_minutes)))
        if settings.health_url:
            steps.append(("health check", lambda: monitor.run_health_check(settings.health_url)))
        if settings.metrics_url:
            steps.append(("metrics probe", lambda: monitor.run_metrics_probe(settings.metrics_url)))
        steps.append(("retention", lambda: monitor.purge_old_events(settings.event_retention_days)))
        for name, step in steps:
            try:
                result = await asyncio.to_thread(step)
                if getattr(result, "alerts", 0):
                    log.info("%s: %s", name, result)
            except FileNotFoundError:
                log.warning("Log file %s not found yet", settings.log_path)
            except Exception:
                log.exception("%s failed", name)
        await asyncio.sleep(settings.scan_interval_seconds)


def create_app(settings: Settings | None = None, start_background: bool = True,
               notifier: Notifier | None = None, clock=datetime.now,
               cloudwatch: CloudWatchLogSource | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = None
        if start_background and (settings.log_path or settings.health_url or settings.metrics_url
                                 or settings.cloudwatch_log_group):
            task = asyncio.create_task(_background_loop(app))
        yield
        if task:
            task.cancel()

    app = FastAPI(title="Incident Monitoring Tool", version="2.1.0", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
    session_factory = make_session_factory(make_engine(settings.database_url))
    ruleset = load_rules(settings.rules_path)
    notifier = notifier or Notifier(settings.slack_webhook_url, settings.notify_severities)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.ruleset = ruleset
    app.state.notifier = notifier
    monitor_metrics = MonitorMetrics()
    app.state.metrics = monitor_metrics
    app.state.monitor = Monitor(session_factory, ruleset, notifier, clock=clock, metrics=monitor_metrics)
    if cloudwatch is None and settings.cloudwatch_log_group:
        cloudwatch = CloudWatchLogSource(settings.cloudwatch_log_group)
    app.state.cloudwatch = cloudwatch

    def as_response(result) -> IngestResponse:
        return IngestResponse(**result.__dict__)

    # ------------------------------------------------------------------ ingestion

    @app.post("/api/ingest", response_model=IngestResponse, tags=["ingestion"])
    def ingest(body: IngestRequest):
        """Analyze log lines sent in the request body."""
        return as_response(app.state.monitor.ingest_lines(body.lines))

    @app.post("/api/ingest/file", response_model=IngestResponse, tags=["ingestion"])
    async def ingest_file(file: UploadFile):
        """Analyze an uploaded log file."""
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "File too large (max 20 MB)")
        lines = content.decode("utf-8", errors="replace").splitlines()
        return as_response(app.state.monitor.ingest_lines(lines))

    @app.post("/api/demo/sample", response_model=IngestResponse, tags=["ingestion"])
    def load_sample():
        """Analyze the bundled sample log (four simulated production incidents). Safe to call twice."""
        if not SAMPLE_LOG.exists():
            raise HTTPException(404, "Sample log not found. Run: python tools/generate_sample_logs.py")
        lines = SAMPLE_LOG.read_text(encoding="utf-8").splitlines()
        return as_response(app.state.monitor.ingest_lines(lines))

    @app.post("/api/scan", response_model=IngestResponse, tags=["ingestion"])
    def scan():
        """Read new lines from the configured application log right now."""
        if not settings.log_path:
            raise HTTPException(400, "MONITOR_LOG_PATH is not configured")
        try:
            return as_response(app.state.monitor.scan_file(settings.log_path))
        except FileNotFoundError:
            raise HTTPException(404, f"Log file not found: {settings.log_path}")

    @app.post("/api/scan/cloudwatch", response_model=IngestResponse, tags=["ingestion"])
    def scan_cloudwatch():
        """Read new events from the configured CloudWatch log group right now."""
        if app.state.cloudwatch is None:
            raise HTTPException(400, "MONITOR_CLOUDWATCH_LOG_GROUP is not configured")
        return as_response(app.state.monitor.scan_cloudwatch(app.state.cloudwatch,
                                                             settings.cloudwatch_lookback_minutes))

    @app.post("/api/metrics-probe", response_model=IngestResponse, tags=["ingestion"])
    def metrics_probe():
        """Scrape the app's Prometheus endpoint once and evaluate metric rules."""
        if not settings.metrics_url:
            raise HTTPException(400, "MONITOR_METRICS_URL is not configured")
        return as_response(app.state.monitor.run_metrics_probe(settings.metrics_url))

    @app.post("/api/health-check", response_model=IngestResponse, tags=["ingestion"])
    def health_check():
        if not settings.health_url:
            raise HTTPException(400, "MONITOR_HEALTH_URL is not configured")
        return as_response(app.state.monitor.run_health_check(settings.health_url))

    # ------------------------------------------------------------------ incidents

    @app.get("/api/incidents", response_model=list[IncidentOut], tags=["incidents"])
    def list_incidents(status: IncidentStatus | None = None,
                       severity: str | None = Query(default=None, pattern="^P[1-4]$")):
        with session_factory() as session:
            items = incident_service.list_incidents(session, status.value if status else None, severity)
            return [IncidentOut.from_model(i) for i in items]

    @app.get("/api/incidents/{incident_id}", response_model=IncidentOut, tags=["incidents"])
    def get_incident(incident_id: int):
        with session_factory() as session:
            return IncidentOut.from_model(_get(session, incident_id))

    @app.post("/api/incidents/{incident_id}/acknowledge", response_model=IncidentOut, tags=["incidents"])
    def acknowledge(incident_id: int, body: AcknowledgeRequest):
        with session_factory.begin() as session:
            try:
                incident = incident_service.acknowledge(session, incident_id, body.assignee.strip(), clock())
            except incident_service.IncidentNotFound as e:
                raise HTTPException(404, str(e))
            except incident_service.InvalidIncidentState as e:
                raise HTTPException(409, str(e))
            return IncidentOut.from_model(incident)

    @app.post("/api/incidents/{incident_id}/resolve", response_model=IncidentOut, tags=["incidents"])
    def resolve(incident_id: int, body: ResolveRequest):
        with session_factory.begin() as session:
            try:
                incident = incident_service.resolve(session, incident_id, body.root_cause.strip(),
                                                    body.resolution.strip(), clock(), body.assignee)
            except incident_service.IncidentNotFound as e:
                raise HTTPException(404, str(e))
            except incident_service.InvalidIncidentState as e:
                raise HTTPException(409, str(e))
            return IncidentOut.from_model(incident)

    # ------------------------------------------------------------------ metrics

    @app.get("/api/metrics", tags=["metrics"])
    def metrics():
        with session_factory() as session:
            return {
                **incident_service.support_metrics(session),
                "last_health_check": (app.state.monitor.last_health.__dict__
                                      if app.state.monitor.last_health else None),
                "last_metrics_probe": app.state.monitor.last_probe or None,
                "notifications_sent": len(notifier.sent),
            }

    @app.get("/api/metrics/trend", response_model=list[TrendPoint], tags=["metrics"])
    def trend(windows: int = Query(default=36, ge=1, le=288)):
        """Request volume, error counts and p95 latency for the most recent log windows."""
        w = ruleset.window_minutes
        with session_factory() as session:
            latest = session.scalar(select(LogEvent.timestamp).order_by(LogEvent.timestamp.desc()).limit(1))
            if latest is None:
                return []
            end = window_start(latest, w) + timedelta(minutes=w)
            start = end - timedelta(minutes=w * windows)
            rows = session.scalars(select(LogEvent).where(LogEvent.timestamp >= start,
                                                          LogEvent.kind == EventKind.REQUEST.value))
            buckets: dict[datetime, list] = {start + timedelta(minutes=w * i): [] for i in range(windows)}
            for row in rows:
                buckets.setdefault(window_start(row.timestamp, w), []).append(_to_event(row))
        points = []
        for ws in sorted(buckets):
            stats = build_stats(buckets[ws], ws, w)
            points.append(TrendPoint(window_start=ws, requests=stats.requests, errors_5xx=stats.errors_5xx,
                                     errors_4xx=stats.errors_4xx, p95_ms=stats.p95_ms))
        return points

    # ------------------------------------------------------------------ misc

    # ------------------------------------------------------------------ rules and runbooks

    @app.get("/api/rules", tags=["rules"])
    def rules():
        """Detection rules currently loaded from rules.yaml."""
        def describe(r) -> str:
            if r.metric == "category_count":
                return f"{r.threshold:g}+ {r.category.lower()} errors in a {ruleset.window_minutes}-minute window"
            if r.metric == "status_count":
                return f"{r.threshold:g}+ responses with status {r.status_label}"
            if r.metric == "status_rate":
                extra = f", excluding {', '.join(map(str, r.exclude_statuses))}" if r.exclude_statuses else ""
                return f"{r.threshold:.0%}+ of requests return {r.status_label}{extra} (min {r.min_requests} requests)"
            return f"p95 latency of {r.threshold:g} ms or more (min {r.min_requests} requests)"

        log_rules = [{"id": r.id, "title": r.title, "severity": r.severity, "runbook": r.runbook,
                      "source": "logs", "condition": describe(r), "suppressed_by": list(r.suppressed_by)}
                     for r in ruleset.rules]
        metric_rules = [{"id": m.id, "title": m.title, "severity": m.severity, "runbook": m.runbook,
                         "source": "metrics",
                         "condition": f"{m.metric} {m.aggregate} ≥ {m.threshold:g} for {m.for_checks} checks in a row",
                         "suppressed_by": []} for m in ruleset.metric_rules]
        health = [{"id": "service_down", "title": "Service health check failing", "severity": "P1",
                   "runbook": "RB-005", "source": "health", "condition": "2 failed health checks in a row",
                   "suppressed_by": []}]
        return {"window_minutes": ruleset.window_minutes, "rules": log_rules + metric_rules + health}

    @app.get("/api/runbooks/{runbook_id}", tags=["rules"])
    def runbook(runbook_id: str):
        """The runbook (Markdown) linked from an incident."""
        if not RUNBOOK_ID.match(runbook_id):
            raise HTTPException(404, "Runbook not found")
        matches = sorted(RUNBOOK_DIR.glob(f"{runbook_id}-*.md"))
        if not matches:
            raise HTTPException(404, f"Runbook {runbook_id} not found")
        text = matches[0].read_text(encoding="utf-8")
        title = next((line.lstrip("# ").strip() for line in text.splitlines() if line.startswith("# ")), runbook_id)
        return {"id": runbook_id, "title": title, "markdown": text}

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics():
        """Prometheus scrape endpoint for the monitor itself."""
        with session_factory() as session:
            m = incident_service.support_metrics(session)
        for severity, count in m["open_by_severity"].items():
            monitor_metrics.incidents_open.labels(severity=severity).set(count)
        if m["mttr_minutes"] is not None:
            monitor_metrics.mttr_minutes.set(m["mttr_minutes"])
        return Response(generate_latest(monitor_metrics.registry), media_type=CONTENT_TYPE_LATEST)

    @app.get("/health", tags=["meta"])
    def own_health():
        return {"status": "UP"}

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def dashboard(request: Request):
        return TEMPLATES.TemplateResponse(request, "dashboard.html", {"window_minutes": ruleset.window_minutes})

    return app


def _get(session, incident_id: int):
    try:
        return incident_service.get_incident(session, incident_id)
    except incident_service.IncidentNotFound as e:
        raise HTTPException(404, str(e))

