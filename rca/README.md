# Root Cause Analyses

> **These are practice exercises.** The incidents were simulated with `tools/generate_sample_logs.py` (log data in `sample_logs/`) and replayed through the monitor. The detection times and evidence come from that replay. The diagnosis and fixes describe how each failure would be handled on the Claims Management System.

| RCA | Incident | Severity | Category |
|---|---|---|---|
| [RCA-001](RCA-001-database-outage.md) | Database connection pool exhausted | P1 | Infrastructure |
| [RCA-002](RCA-002-slow-claim-listing.md) | Slow claim listing (p95 ≈ 5.6 s) | P3 | Performance |
| [RCA-003](RCA-003-admin-brute-force.md) | Brute-force attempts on the admin account (lockout held) | P3 | Security |
| [RCA-004](RCA-004-approval-null-pointer.md) | NullPointerException on claim approval after a deploy | P2 | Code defect |

Template: [RCA-TEMPLATE.md](RCA-TEMPLATE.md)
