# Changelog

Format based on [Keep a Changelog](https://keepachangelog.com/); versions follow [Semantic Versioning](https://semver.org/).

## [2.1.0] - 2026-11-29

### Added
- Redesigned dashboard: incident timeline across the log window (severity lanes plus traffic and error bars), live status banner, response timeline per incident, syntax-highlighted evidence, in-app runbooks, detection-rules view, drag-and-drop log upload, one-click sample data, keyboard and mobile support. Fonts bundled for offline use.
- `POST /api/demo/sample`, `GET /api/rules`, `GET /api/runbooks/{id}`.

## [2.0.0] - 2026-11-29

### Added
- CloudWatch Logs source with checkpointing, so the monitor can watch the app on AWS ECS.
- Metrics probe: scrapes the app's Prometheus endpoint and evaluates `metric_rules` (DB pool saturation, CPU), firing only after N consecutive breaches.
- `/metrics` endpoint exposing the monitor's own Prometheus metrics (open incidents, MTTR, rule firings, scan durations).
- PostgreSQL support (`psycopg`) for running on RDS.
- Status-list rules (`statuses: [401, 429]`) so failed logins and lockouts are counted together.
- Deploy workflow (ECR + ECS via GitHub OIDC), ADRs and an interview guide.

### Changed
- Brute-force scenario in the sample log now uses `POST /api/auth/login` with lockout (401, then 429).

## [1.0.0] - 2026-11-28

### Added
- Log tailing with rotation handling, Java stack-trace folding, rule-based detection over 5-minute windows.
- Symptom suppression, incident grouping, escalation, acknowledge/resolve workflow, MTTA/MTTR.
- Health checks, Slack alerts, dashboard, sample-log generator, runbooks and RCAs.
