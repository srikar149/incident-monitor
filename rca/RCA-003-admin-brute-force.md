# RCA-003: Brute-force attempts on the admin account

*Simulated incident (practice exercise). Replayed from `sample_logs/claims-app-sample.log`.*

| Field | Value |
|---|---|
| Incident | INC-000003 |
| Severity | P3 |
| Detected by | Monitor rule `auth_failures` (54 responses with 401/429 in the 10:40 window, threshold 15) |
| Duration | 10:40 → 10:45 |

## Summary
An automated client sent 54 login attempts for the `admin` account in 5 minutes. The account lockout worked as designed: after the 5th wrong password (`401 INVALID_CREDENTIALS`), the account was locked, and the remaining attempts got `429 ACCOUNT_LOCKED` without the password even being checked. No attempt succeeded.

## Impact
- **No unauthorized access.** No `LOGIN_SUCCEEDED` for `admin` during or after the window.
- **Side effect:** the real admin couldn't log in for 15 minutes. This is the known trade-off of username-based lockout: an attacker can deliberately lock out a known user.

## Timeline
| Time | Event |
|---|---|
| 10:40 | First `POST /api/auth/login` with status 401 for `admin` |
| 10:40 | 5th failure → `event=ACCOUNT_LOCKED user=admin lockedForMinutes=15` |
| 10:40–10:45 | 49 further attempts rejected with 429 (cheap: no BCrypt check) |
| next scan | Monitor opens INC-000003 (P3). The 4xx-rate rule was suppressed as a duplicate symptom |

## Root cause
- **Trigger:** password guessing against a predictable username (`admin`).
- **Why it was possible to keep trying:** lockout is per username, not per client, so the attacker wasn't slowed down. They just got 429s.

## Resolution
- Rotated the admin password; confirmed no successful logins from unknown sources.
- Blocked the source IP range at the edge.

## Action items
| Action | Type |
|---|---|
| Per-IP rate limiting on `/api/auth/login` (AWS WAF rate-based rule), so attackers are throttled before they can lock out real users | Prevent |
| Log the client IP in the access log (currently only the attempted username is logged) | Detect |
| MFA and a non-default username for admin accounts | Prevent |
| Keep `auth_failures` counting 401 and 429 together (worked as designed) | Detect |
