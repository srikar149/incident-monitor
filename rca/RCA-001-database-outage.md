# RCA-001: Database connection pool exhausted

*Simulated incident (practice exercise). Replayed from `sample_logs/claims-app-sample.log`.*

| Field | Value |
|---|---|
| Incident | INC-000001 |
| Severity | P1 |
| Detected by | Monitor rule `database_errors` (40+ DATABASE errors per 5-minute window, threshold 3) |
| Duration | 09:20 → 09:30 (10 min of errors) |

## Summary
The claims API lost its database connections for about 10 minutes. Requests waited 5 seconds for a connection from the HikariCP pool, then failed with `503 DATABASE_UNAVAILABLE`. Customers could not file or view claims. Service recovered once the database accepted connections again.

## Impact
- 84 requests failed with 503 between 09:20 and 09:30, across `GET /api/claims` and `GET /api/claims/{id}`.
- Every failed request also took ~5 s (the pool timeout), so the user experience was a long wait followed by an error.
- No data loss: the failures happened before any transaction started (`CannotCreateTransactionException`).

## Timeline
| Time | Event |
|---|---|
| 09:20:01 | First `HikariPool-1 - Connection is not available, request timed out after 5000ms` warning |
| 09:20:11 | First `errorCode=DATABASE_UNAVAILABLE status=503` |
| next scan | Monitor opens INC-000001 (P1) and sends a Slack alert. The 5xx-rate and latency rules also fired but were suppressed as symptoms of the database incident. |
| 09:25 | Second window fires; the same incident is updated (no duplicate alert) |
| 09:30 | Errors stop; health back to `UP` |

## Root cause (5 Whys)
1. **Why did requests fail?** The app couldn't get a database connection within 5 s.
2. **Why no connection?** The stack trace ends with `PSQLException: Connection to db:5432 refused`, so PostgreSQL wasn't accepting connections.
3. **Why?** The database container restarted (in this scenario, after the host ran low on memory).
4. **Why did the app keep failing for the whole restart?** Every request blocked for the full 5 s pool timeout, and Spring Boot's default health check doesn't take the instance out of the load balancer.
5. **Underlying cause:** no memory limit or alerting on the DB host, and no fail-fast behaviour in the app while the DB is down.

## Resolution
Database restarted and connections recovered automatically. Verified `/actuator/health` = `UP` and a smoke test of `GET /api/claims`.

## Action items
| Action | Type |
|---|---|
| Set memory limits and a restart policy on the `db` service; alert on host memory | Prevent |
| Lower `spring.datasource.hikari.connection-timeout` from 5000 to 2000 ms so requests fail faster | Mitigate |
| Enable the Actuator DB health indicator for readiness so the load balancer stops routing traffic to an instance that can't reach the DB | Mitigate |
| Keep the `database_errors` rule as P1 with symptom suppression (worked as designed: one alert instead of three) | Detect |
| Alert earlier on pool pressure: the monitor's metrics probe now fires `db_pool_saturation` (P2) when `hikaricp_connections_pending` stays above 5, before requests start failing (done in v2.0) | Detect |
