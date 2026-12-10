# RCA-002: Slow claim listing

*Simulated incident (practice exercise). Replayed from `sample_logs/claims-app-sample.log`.*

| Field | Value |
|---|---|
| Incident | INC-000002 |
| Severity | P3 |
| Detected by | Monitor rule `slow_responses` (p95 ≈ 5.6 s, threshold 2 s) |
| Duration | 10:05 → 10:15 |

## Summary
`GET /api/claims` took 2.5–6 s for admins and adjusters for about 10 minutes. Other endpoints were normal. No errors were returned, so without latency monitoring this would only have shown up as user complaints.

## Impact
Admin and adjuster claim lists were slow (about 100 requests affected). Customers were not affected.

## Root cause
- Only list requests from `admin`, `adjuster1` and `adjuster2` were slow. These roles query by status or across all claims (`findAll` / `findByStatus` with `ORDER BY created_at DESC`).
- In this scenario the `claims` table had grown after a bulk import, and there was no index on `status` or `created_at`, so each page required a full table scan plus a sort.
- The bulk import ran during business hours, adding I/O pressure.

## Resolution
Added indexes:

```sql
CREATE INDEX idx_claims_status_created ON claims (status, created_at DESC);
CREATE INDEX idx_claims_created ON claims (created_at DESC);
```

Confirmed with `EXPLAIN ANALYZE` that the query uses an index scan; p95 back under 100 ms.

## Action items
| Action | Type |
|---|---|
| Ship the indexes as a Flyway migration so every environment gets them (done: `V1__initial_schema.sql` in claims-management-system v2.0) | Prevent |
| Schedule bulk imports outside business hours | Prevent |
| Add a load test for the list endpoint with 100k claims to CI (nightly) | Detect |
