# RCA-004: NullPointerException on claim approval after a deploy

*Simulated incident (practice exercise). Replayed from `sample_logs/claims-app-sample.log`.*

| Field | Value |
|---|---|
| Incident | INC-000004 |
| Severity | P2 |
| Detected by | Monitor rule `server_error_rate` (about 40% of requests returned 5xx, threshold 5%) |
| Duration | 11:10 → 11:20 |

## Summary
After a deploy, adjusters got `500 INTERNAL_ERROR` when changing a claim's status. The error was a `NullPointerException` in `ClaimService.validateTransitionRules`. The deploy was rolled back and the bug fixed with a regression test.

## Impact
47 status-change requests failed (`POST /api/claims/{id}/status`). Adjusters couldn't approve or reject claims for about 10 minutes. No data was corrupted, because the exception was thrown before the transaction committed.

## Timeline
| Time | Event |
|---|---|
| ~11:05 | Release deployed (refactor of approval validation) |
| 11:10 | First `errorCode=INTERNAL_ERROR status=500 path=/api/claims/{id}/status` |
| next scan | Monitor opens INC-000004 (P2) and sends a Slack alert. A separate 5xx incident from 09:20 had already ended, so the grouping window kept them apart. |
| 11:20 | Rollback complete; errors stop |

## Root cause (5 Whys)
1. **Why the 500?** `NullPointerException: Cannot invoke "java.math.BigDecimal.compareTo(...)" because "approved" is null`.
2. **Why was `approved` null?** The UI sent `{"status":"APPROVED"}` without `approvedAmount` when the adjuster left the field empty.
3. **Why wasn't that rejected with a 4xx?** The refactor moved the `approvedAmount == null` check below the `compareTo` call.
4. **Why didn't tests catch it?** No test covered "approve without an amount"; the existing tests always sent an amount.
5. **Underlying cause:** a missing negative test for a required field. Code review focused on the happy path.

## Resolution
- Rolled back to the previous release.
- Fix: check `approvedAmount == null` first and throw `BusinessRuleException` ("approvedAmount is required to approve a claim"), which returns 422 instead of 500.
- Added the regression test `ClaimServiceTest.ChangeStatus.approveRequiresAmount`.

## Action items
| Action | Type |
|---|---|
| Regression test for approve-without-amount (done) | Prevent |
| Pull request checklist item: "negative test for each new required field" | Prevent |
| The UI now marks the approved amount as `required` | Prevent |
| Deploy with a 10-minute watch on the monitor dashboard; roll back automatically if a P1/P2 opens | Mitigate |
