# 0004: Metrics probe with consecutive-breach confirmation

**Status:** Accepted

## Context
Logs show failures after they happen. Some problems are visible earlier in metrics. For example, threads waiting for a database connection (`hikaricp_connections_pending`) build up before requests start timing out.

## Decision
- When `MONITOR_METRICS_URL` is set, the monitor scrapes the app's Prometheus endpoint (`/actuator/prometheus`) on each cycle and evaluates `metric_rules` from `rules.yaml`:
  - `db_pool_saturation` (P2): pending connections ≥ 5.
  - `high_cpu` (P3): process CPU ≥ 90%.
- A rule must breach on `for_checks` consecutive probes before it alerts (the same idea as Prometheus' `for:` clause), so one spike doesn't page anyone.
- Metric alerts go through the same incident pipeline: grouping, idempotency, notifications and runbooks.
- If the scrape fails, the probe logs a warning and doesn't alert; the health check already covers "the app is unreachable".

## Consequences
- **Good:** earlier warning for capacity problems, using the same incident workflow.
- **Trade-off:** it overlaps with Prometheus alert rules. Prometheus is the better choice at scale; the probe keeps the monitor useful where Prometheus isn't running (for example the minimal AWS deployment).
