# RB-006: High client error rate (4xx)

**Fires when:** 30% or more of requests in a window return 4xx, excluding 401 (covered by RB-004).
**Severity:** P4.

## Steps
1. Group by error code: `tail -2000 logs/claims-app.log | grep -o "errorCode=[A-Z_]*" | sort | uniq -c | sort -rn`.
2. `VALIDATION_FAILED` spike: did the UI or an API client change? Check the `fields=[...]` in the warning lines to see which field is failing.
3. `CLAIM_NOT_FOUND` spike: broken links or a client using stale ids.
4. `ACCESS_DENIED` spike: a role or permission change, or users being sent to screens they can't use.
5. Open a ticket for the owning team with examples (request ids). This is rarely an emergency.
