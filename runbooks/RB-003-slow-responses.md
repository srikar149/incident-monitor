# RB-003: Slow API responses (p95 latency)

**Fires when:** p95 latency of requests in a 5-minute window is 2000 ms or more (minimum 20 requests). Suppressed during a database outage.
**Severity:** P3.

## 1. Confirm
- [ ] Evidence shows the slowest requests. Is it one `path` (for example `GET /api/claims`) or everything?
- [ ] `grep "path=/api/claims " logs/claims-app.log | awk -F'durationMs=' '{split($2,a," "); print a[1]}' | sort -n | tail` shows the worst durations.

## 2. Diagnose
| Symptom | Likely cause | Check |
|---|---|---|
| Only list endpoints slow | Missing index or a very large page | `EXPLAIN ANALYZE` the claims query; check `size` in requests |
| Everything slow | CPU, memory or GC pressure | `docker stats`, `/actuator/metrics/jvm.memory.used` |
| Slow, then 503s | Connection pool starving | Escalate to RB-001 |

## 3. Fix
- Add the missing index (for example on `claims(customer_id, created_at)` or `claims(status)`) and confirm the plan uses it.
- Keep the page size capped (the API already limits it to 100).
- Scale the API horizontally if CPU-bound.

## 4. Verify
- [ ] p95 back under 500 ms on the dashboard trend chart.
