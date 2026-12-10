# Incident Monitoring Tool

[![CI](https://github.com/srikar149/incident-monitor/actions/workflows/ci.yml/badge.svg)](https://github.com/srikar149/incident-monitor/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)
![Coverage](https://img.shields.io/badge/coverage-97%25-brightgreen)
![License](https://img.shields.io/badge/license-MIT-blue)

A production-support tool that watches an application the way an L2 support or SRE team does. It reads the app's logs (a local file, or CloudWatch Logs on AWS), its health endpoint and its Prometheus metrics. It detects problems with configurable rules, opens prioritized incidents (P1–P4) with evidence and a runbook link, alerts Slack, and tracks every incident to resolution with MTTA and MTTR.

It monitors the [Insurance Claims Management System](https://github.com/srikar149/claims-management-system) (Spring Boot) and understands its structured `key=value` log format.

![Dashboard demo](docs/demo.gif)

## Highlights

- **Incident command dashboard:** a timeline shows every incident on its severity lane against traffic and error spikes, so you can see what broke and when at a glance. Each incident opens with its evidence log lines (syntax-highlighted), its runbook rendered in-app, and a detected → acknowledged → resolved timeline. One click loads a sample day of production incidents.

- **Four simulated production incidents → exactly four incidents.** A database outage, slow responses, a brute-force login attack and a post-deploy bug are each detected once. Symptoms are suppressed: the outage's 503s and slow requests don't page separately.
- **Runs anywhere:** tails a local log file (with rotation handling), or reads **CloudWatch Logs** with checkpoints when the app runs on **AWS ECS Fargate**.
- **Metrics probe:** scrapes the app's `/actuator/prometheus` and alerts on DB connection-pool saturation or high CPU, but only after N consecutive breaches.
- **Observable itself:** exposes its own Prometheus `/metrics` (open incidents, MTTR, rule firings, scan duration).
- **Incident lifecycle:** `OPEN → ACKNOWLEDGED → RESOLVED`, with assignee, root cause, resolution, MTTA/MTTR, [runbooks](runbooks/) and [root-cause analyses](rca/).
- **88 tests at 97% coverage,** including AWS calls stubbed with botocore `Stubber` and HTTP mocked with `httpx.MockTransport`.

## Architecture

```mermaid
flowchart LR
    subgraph sources["Inputs"]
        file["Log file<br/>(tail + rotation)"]
        cw["CloudWatch Logs<br/>(FilterLogEvents + checkpoint)"]
        health["/actuator/health"]
        prom["/actuator/prometheus"]
    end
    file & cw --> parser["Parser<br/>stack-trace folding"]
    parser --> classifier["Classifier<br/>REQUEST / ERROR + category"]
    classifier --> events[("log_events")]
    events --> detector["Detector<br/>5-min windows, p95,<br/>rules.yaml, suppression"]
    health --> hc["Health check<br/>2 failures → P1"]
    prom --> probe["Metrics probe<br/>N consecutive breaches"]
    detector & hc & probe --> incidents["Incident service<br/>dedupe, group, escalate"]
    incidents --> db[("incidents<br/>SQLite / PostgreSQL")]
    incidents --> slack["Slack (P1/P2)"]
    db --> ui["Dashboard + REST API"]
    db --> metrics["/metrics for Prometheus"]
```

| Decision | Why | ADR |
|---|---|---|
| Rules over fixed 5-minute windows keyed by log time | Explainable, tunable in YAML, deterministic replays | [0001](docs/adr/0001-rule-based-windowed-detection.md) |
| Suppression, grouping, `(rule, window)` uniqueness | One page per real problem; safe re-scans | [0002](docs/adr/0002-noise-reduction.md) |
| File and CloudWatch sources behind one ingest path | Same detection on a laptop and on AWS | [0003](docs/adr/0003-log-sources.md) |
| Metrics probe with `for_checks` | Earlier warning without flapping | [0004](docs/adr/0004-metrics-probe.md) |

## Detection rules

| Rule | Fires when | Severity | Runbook |
|---|---|---|---|
| `database_errors` | ≥ 3 database errors in a window | P1 | [RB-001](runbooks/RB-001-database-connectivity.md) |
| `server_error_rate` | ≥ 5% of requests 5xx (min 20); suppressed by `database_errors` | P2 | [RB-002](runbooks/RB-002-elevated-5xx.md) |
| `slow_responses` | p95 ≥ 2000 ms (min 20); suppressed by `database_errors` | P3 | [RB-003](runbooks/RB-003-slow-responses.md) |
| `auth_failures` | ≥ 15 responses with 401 or 429 (lockout) | P3 | [RB-004](runbooks/RB-004-failed-logins.md) |
| `client_error_rate` | ≥ 30% 4xx excluding 401/429; suppressed by `auth_failures` | P4 | [RB-006](runbooks/RB-006-client-errors.md) |
| `service_down` | Health check fails twice in a row | P1 | [RB-005](runbooks/RB-005-service-down.md) |
| `db_pool_saturation` (metric) | `hikaricp_connections_pending` ≥ 5 for 2 checks | P2 | [RB-001](runbooks/RB-001-database-connectivity.md) |
| `high_cpu` (metric) | `process_cpu_usage` ≥ 0.9 for 3 checks | P3 | [RB-003](runbooks/RB-003-slow-responses.md) |

## Quick start (macOS)

**Prerequisites:** [Homebrew](https://brew.sh), then `brew install python@3.12 git`.

```bash
git clone https://github.com/srikar149/incident-monitor.git
cd incident-monitor
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest --cov
uvicorn app.asgi:app --port 8000
```

1. Open http://localhost:8000 and click **Load sample incidents**. You can also drag `sample_logs/claims-app-sample.log` onto the timeline.
2. Select an incident to see its evidence and runbook. Acknowledge it, then resolve it with a root cause; MTTA and MTTR update.
3. Explore the API at http://localhost:8000/docs and the monitor's metrics at http://localhost:8000/metrics.

The sample day contains four simulated production incidents:

| Time (sample log) | Scenario | Result |
|---|---|---|
| 09:20–09:30 | Database outage: pool exhausted, 503s | **P1** Database connectivity failure |
| 10:05–10:15 | Slow claim listing (2.5–6 s) | **P3** Slow API responses |
| 10:40–10:45 | 54 login attempts on `admin`: 401s, then 429 after lockout | **P3** Spike in failed logins |
| 11:10–11:20 | `NullPointerException` on approvals after a deploy | **P2** Elevated 5xx error rate |

To create a new variation of the sample: `python tools/generate_sample_logs.py --seed 7 --date 2026-12-01`.

### Watch the live Claims app

```bash
export MONITOR_LOG_PATH=~/projects/claims-management-system/backend/logs/claims-app.log
export MONITOR_HEALTH_URL=http://localhost:8080/actuator/health
export MONITOR_METRICS_URL=http://localhost:8080/actuator/prometheus
uvicorn app.asgi:app --port 8000
```

For the full stack with Prometheus and Grafana, run `docker compose --profile observability up --build` in the claims repo (clone both repos side by side). See that repo's README.

### Deploy to AWS
The infrastructure lives in the claims repo (`infra/terraform`). It runs this monitor as a second ECS Fargate service that reads the API's CloudWatch log group. `.github/workflows/deploy.yml` builds the image, pushes it to ECR and rolls out the service using GitHub OIDC.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `MONITOR_LOG_PATH` | (none) | Log file to tail |
| `MONITOR_CLOUDWATCH_LOG_GROUP` | (none) | CloudWatch log group to read instead of a file (e.g. `/ecs/claims-dev-api`) |
| `MONITOR_CLOUDWATCH_LOOKBACK_MINUTES` | `15` | How far back the first CloudWatch scan reads |
| `MONITOR_HEALTH_URL` | (none) | Health endpoint to poll |
| `MONITOR_METRICS_URL` | (none) | Prometheus endpoint for metric rules |
| `MONITOR_SCAN_INTERVAL_SECONDS` | `30` | Background cycle interval |
| `MONITOR_DATABASE_URL` | `sqlite:///./monitor.db` | Any SQLAlchemy URL, e.g. `postgresql+psycopg://user:pw@host/db` |
| `MONITOR_RULES_PATH` | `rules.yaml` | Detection rules |
| `SLACK_WEBHOOK_URL` | (none) | Slack incoming webhook |
| `MONITOR_NOTIFY_SEVERITIES` | `P1,P2` | Severities that notify |
| `MONITOR_EVENT_RETENTION_DAYS` | `7` | Raw event retention |

## API

Interactive docs: http://localhost:8000/docs

| Method | Path | Description |
|---|---|---|
| POST | `/api/ingest/file` · `/api/ingest` | Analyze an uploaded log file / JSON lines |
| POST | `/api/demo/sample` | Analyze the bundled sample day |
| GET | `/api/rules` · `/api/runbooks/{id}` | Detection rules in plain language; runbook Markdown |
| POST | `/api/scan` · `/api/scan/cloudwatch` | Scan the configured file / CloudWatch log group now |
| POST | `/api/health-check` · `/api/metrics-probe` | Run one health check / metrics probe now |
| GET | `/api/incidents?status=&severity=` | Incidents (active and most severe first) |
| GET | `/api/incidents/{id}` | Details with evidence |
| POST | `/api/incidents/{id}/acknowledge` · `/resolve` | Workflow actions |
| GET | `/api/metrics` · `/api/metrics/trend` | MTTA/MTTR, open counts; per-window requests, 4xx/5xx, p95 |
| GET | `/metrics` | Prometheus metrics for the monitor itself |

## Project structure

```
app/
├── parser.py, classifier.py   Log parsing and event classification
├── rules.py, detector.py      rules.yaml model, window stats, evaluation, suppression
├── incidents.py               Lifecycle, grouping/escalation, MTTA/MTTR
├── monitor.py                 Orchestration: file/CloudWatch scans, health checks, metrics probe
├── sources/cloudwatch.py      CloudWatch Logs reader
├── probe.py, metrics.py       Prometheus scraping and the monitor's own metrics
├── notifier.py, health.py     Slack alerts, Actuator health client
├── main.py, templates/        FastAPI app, background loop, dashboard page
└── static/                    Dashboard CSS/JS, Chart.js, bundled fonts (OFL)
runbooks/   rca/   docs/adr/   tools/generate_sample_logs.py
```

## Documentation
- [Runbooks](runbooks/): first-response checklists per rule
- [Root-cause analyses](rca/): four simulated incidents (practice exercises)
- [ADRs](docs/adr/): design decisions and trade-offs
- [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)
