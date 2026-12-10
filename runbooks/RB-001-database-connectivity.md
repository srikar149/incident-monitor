# RB-001: Database connectivity failure

**Fires when:** 3 or more `DATABASE` errors appear in one 5-minute window (`errorCode=DATABASE_UNAVAILABLE`, `CannotCreateTransactionException`, `HikariPool ... Connection is not available`, `PSQLException`).
**Severity:** P1. Customers get `503` on most requests.

## 1. Confirm (2 min)
- [ ] Open the incident evidence. Do the lines show `DATABASE_UNAVAILABLE` and a Hikari or PostgreSQL exception?
- [ ] `curl -s http://localhost:8080/actuator/health`. Is it `DOWN` or timing out?
- [ ] `docker compose ps db`. Is the database container running and healthy?

## 2. Contain
- [ ] Post in the incident channel: "Investigating claims API database errors; claim submission and lookup are failing."
- [ ] If a deploy or config change went out in the last hour, prepare to roll it back.

## 3. Diagnose
| Check | Command | What it tells you |
|---|---|---|
| DB reachable from the app host | `pg_isready -h <db-host> -p 5432` | Network or DB process down |
| DB logs | `docker compose logs --tail=200 db` | Crash, out of disk, too many connections |
| Connection count | `psql -c "select count(*), state from pg_stat_activity group by state;"` | Pool exhausted by idle-in-transaction sessions |
| Long-running queries | `psql -c "select pid, now()-query_start as age, query from pg_stat_activity where state <> 'idle' order by age desc limit 5;"` | One slow query holding connections |
| Disk | `df -h` on the DB host | Postgres stops accepting writes when the disk is full |

## 4. Fix
- **DB container stopped:** `docker compose up -d db`, then watch `/actuator/health` return `UP`.
- **Pool exhausted by a stuck query:** cancel it with `select pg_cancel_backend(<pid>);` (use `pg_terminate_backend` only if cancel fails).
- **Too many connections:** check `max_connections` against the Hikari pool size (`spring.datasource.hikari.maximum-pool-size`) times the number of app instances.
- **App doesn't recover after the DB is back:** restart the API: `docker compose restart api`.

## 5. Verify
- [ ] `/actuator/health` returns `UP`.
- [ ] No new `DATABASE_UNAVAILABLE` lines for 10 minutes.
- [ ] A smoke test passes: `curl -s -o /dev/null -w "%{http_code}" -H "Content-Type: application/json" -d '{"username":"customer1","password":"..."}' http://localhost:8080/api/auth/login` returns `200`.

## 6. Close
Resolve the incident in the monitor with the root cause and resolution. For P1, write an RCA within 2 business days (template: `rca/RCA-TEMPLATE.md`).
