# RB-002: Elevated 5xx error rate

**Fires when:** 5% or more of requests in a 5-minute window return 5xx (minimum 20 requests). It is suppressed while RB-001 (database) is firing, because a DB outage causes 5xx as a symptom.
**Severity:** P2.

## 1. Confirm
- [ ] Look at the evidence lines: which `path` values fail? One endpoint or all of them?
- [ ] Find the matching error lines: `grep "status=500" logs/claims-app.log | tail -20`, then open the stack trace under the `errorCode=INTERNAL_ERROR` line.

## 2. Contain
- [ ] Did a deploy go out shortly before `first_seen`? If yes and the errors started right after, **roll back first, debug second.**
- [ ] If only one endpoint fails, tell support which action is affected (for example "adjusters cannot approve claims").

## 3. Diagnose
- Read the top frame of the exception that belongs to `com.srikar.claims`. That is usually the bug location.
- Reproduce with the same request: take the `requestId`, find the access line, replay the method and path in Swagger or curl with test data.
- Common causes: an unexpected `null` (missing validation), a new enum value, or a downstream timeout.

## 4. Fix
- Hotfix: add validation or a null check, plus a unit test that reproduces the failure (`ClaimServiceTest`), then ship through CI.
- If the bug is in input handling, also add an API test (`ClaimApiIntegrationTest`) that asserts a 4xx instead of a 500.

## 5. Verify
- [ ] 5xx rate back under 1% for 15 minutes on the dashboard trend chart.
- [ ] The failing request now succeeds, or fails with a clear 4xx.
