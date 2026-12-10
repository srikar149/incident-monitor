# RB-005: Service health check failing

**Fires when:** `GET /actuator/health` fails or reports anything other than `UP` on 2 consecutive checks.
**Severity:** P1.

## 1. Confirm
- [ ] `curl -sv http://<host>:8080/actuator/health`. Do you get connection refused, a timeout, or `DOWN`?
- [ ] `docker compose ps`. Is the `api` container running, restarting or exited?

## 2. Fix by symptom
| Symptom | Action |
|---|---|
| Container exited | `docker compose logs --tail=200 api`. Look for the startup error (bad config, port in use, DB unreachable), fix it, then `docker compose up -d api` |
| Restart loop with `OutOfMemoryError` | Raise the memory limit or set `-Xmx`, then restart |
| `DOWN` with DB detail | Follow RB-001 |
| Up locally but monitor can't reach it | Check the network or DNS between the monitor and the API, and the `MONITOR_HEALTH_URL` value |

## 3. Verify
- [ ] Health is `UP` on 3 consecutive checks.
- [ ] Smoke test: log in and list claims.
