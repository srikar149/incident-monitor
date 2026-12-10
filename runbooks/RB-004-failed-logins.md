# RB-004: Spike in failed logins (401/429)

**Fires when:** 15 or more responses with status 401 (`INVALID_CREDENTIALS`) or 429 (`ACCOUNT_LOCKED`) in a 5-minute window.
**Severity:** P3. Raise it to P2 if an admin account is targeted and the attempts continue after the lock expires.

The claims app already locks a username for 15 minutes after 5 failed logins within 15 minutes. This alert means someone is trying anyway.

## 1. Confirm
- [ ] Which accounts are targeted? The access log records the attempted username on the login endpoint:
  ```bash
  grep "path=/api/auth/login" logs/claims-app.log | grep -E "status=(401|429)" | grep -o "user=[^ ]*" | sort | uniq -c | sort -rn | head
  ```
- [ ] One account means password guessing; many accounts means credential stuffing.
- [ ] Lockouts: `grep "event=ACCOUNT_LOCKED" logs/claims-app.log | tail`.
- [ ] Did any targeted account log in successfully from an unexpected source? `grep "event=LOGIN_SUCCEEDED user=<name>"`.

## 2. Contain
- [ ] Tell the account owner and security. If it's an admin account, rotate its password.
- [ ] Block the source at the edge: an AWS WAF IP set or rate-based rule on the CloudFront distribution. The client IP is in the CloudFront/ALB access logs.

## 3. Follow-up tickets
- Per-IP rate limiting (AWS WAF rate-based rule on `/api/auth/login`).
- Log the client IP (`X-Forwarded-For`) in the app's access log.
- MFA for admin accounts.

## 4. Verify
- [ ] 401/429 counts back to baseline (a few per window) for 30 minutes.
- [ ] No successful logins for targeted accounts from unknown sources.
