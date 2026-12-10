# Runbooks

Each incident links to a runbook. A runbook is the first-response checklist: how to confirm the problem, contain it, fix it and verify the fix.

| ID | Incident | Default severity |
|---|---|---|
| [RB-001](RB-001-database-connectivity.md) | Database connectivity failure | P1 |
| [RB-002](RB-002-elevated-5xx.md) | Elevated 5xx error rate | P2 |
| [RB-003](RB-003-slow-responses.md) | Slow API responses (p95 latency) | P3 |
| [RB-004](RB-004-failed-logins.md) | Spike in failed logins (401/429) | P3 |
| [RB-005](RB-005-service-down.md) | Service health check failing | P1 |
| [RB-006](RB-006-client-errors.md) | High client error rate (4xx) | P4 |

## Severity and response targets

| Severity | Meaning | Acknowledge within | Update stakeholders |
|---|---|---|---|
| P1 | Outage or data at risk; customers cannot file or view claims | 15 min | every 30 min |
| P2 | Major feature broken or degraded for many users | 30 min | every 1 h |
| P3 | Minor degradation; workaround exists | 4 h | daily |
| P4 | Low impact, investigate during business hours | 1 business day | n/a |

## Useful commands (claims app)

```bash
# Is the app up?
curl -s http://localhost:8080/actuator/health

# Last errors, with the request that caused them
grep -E " (ERROR|WARN) " logs/claims-app.log | tail -50

# Follow one request end to end (request id from the X-Request-Id header or the access log)
grep "requestId=3f9a1c2e" logs/claims-app.log

# Error codes in the last 1000 lines, most frequent first
tail -1000 logs/claims-app.log | grep -o "errorCode=[A-Z_]*" | sort | uniq -c | sort -rn

# Container status and logs (docker compose deployment)
docker compose ps
docker compose logs --tail=200 api
```
