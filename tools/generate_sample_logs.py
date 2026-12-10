"""Generate a realistic Claims Management System log with four simulated production incidents.

The output uses exactly the format written by the claims app (logback-spring.xml), so it can be
fed to the monitor to demo and test detection without running the Java app.

Scenarios (all times on the simulated day):
  09:20-09:30  Database outage: connection pool exhausted, 503 DATABASE_UNAVAILABLE      -> P1
  10:05-10:15  Slow claim listing: p95 latency 2.5-6 s on GET /api/claims               -> P3
  10:40-10:45  Brute-force login attempts on admin: 401s, then 429 after lockout        -> P3
  11:10-11:20  Bug after a deploy: NullPointerException on status changes (500)         -> P2

Usage:
    python tools/generate_sample_logs.py                       # writes sample_logs/claims-app-sample.log
    python tools/generate_sample_logs.py --out my.log --date 2026-11-27 --seed 7
"""
from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta
from pathlib import Path

ACCESS = "c.s.c.config.RequestLoggingFilter"
HANDLER = "c.s.c.exception.GlobalExceptionHandler"
SERVICE = "c.s.claims.service.ClaimService"
HIKARI = "com.zaxxer.hikari.pool.HikariPool"
AUTH = "c.s.claims.security.LoginAttemptService"

USERS = ["customer1", "cust-a91f", "cust-77c2", "cust-3be0", "adjuster1", "adjuster2", "admin"]
NORMAL_ENDPOINTS = [
    ("GET", "/api/claims", 200, (15, 90)),
    ("GET", "/api/claims/{id}", 200, (8, 40)),
    ("GET", "/api/claims/{id}/history", 200, (8, 35)),
    ("POST", "/api/claims", 201, (30, 120)),
    ("PUT", "/api/claims/{id}", 200, (25, 90)),
    ("POST", "/api/claims/{id}/status", 200, (25, 110)),
    ("GET", "/api/auth/me", 200, (5, 20)),
    ("POST", "/api/auth/login", 200, (60, 140)),
]


class LogWriter:
    def __init__(self, rng: random.Random):
        self.rng = rng
        self.lines: list[tuple[datetime, str]] = []
        self.thread_no = 0

    def thread(self) -> str:
        self.thread_no = self.thread_no % 10 + 1
        return f"http-nio-8080-exec-{self.thread_no}"

    def add(self, ts: datetime, level: str, logger: str, message: str, thread: str | None = None,
            extra: list[str] | None = None) -> None:
        head = f"{ts.isoformat(timespec='milliseconds')} {level:<5} [{thread or self.thread()}] {logger} - {message}"
        self.lines.append((ts, "\n".join([head, *(extra or [])])))

    def request(self, ts: datetime, method: str, path: str, status: int, duration: int, user: str) -> None:
        rid = "%08x" % self.rng.getrandbits(32)
        self.add(ts + timedelta(milliseconds=duration), "INFO", ACCESS,
                 f"requestId={rid} method={method} path={path} status={status} durationMs={duration} user={user}")

    def render(self) -> str:
        return "\n".join(line for _, line in sorted(self.lines, key=lambda x: x[0])) + "\n"


def normal_traffic(w: LogWriter, start: datetime, end: datetime, per_minute: tuple[int, int]) -> None:
    rng = w.rng
    t = start
    while t < end:
        for _ in range(rng.randint(*per_minute)):
            ts = t + timedelta(seconds=rng.uniform(0, 60))
            method, path, status, (lo, hi) = rng.choice(NORMAL_ENDPOINTS)
            path = path.replace("{id}", str(rng.randint(1, 400)))
            user = rng.choice(USERS)
            # A trickle of ordinary client errors.
            roll = rng.random()
            if roll < 0.03:
                status = 400
                w.add(ts, "WARN", HANDLER, f'errorCode=VALIDATION_FAILED status=400 path={path} '
                                          f'message="fields=[policyNumber]"')
            elif roll < 0.05:
                status = 404
                w.add(ts, "WARN", HANDLER, f'errorCode=CLAIM_NOT_FOUND status=404 path={path} '
                                          f'message="Claim {path.split("/")[3] if path.count("/") >= 3 else 1} was not found"')
            elif roll < 0.06:
                status = 401
                user = "anonymous"
            w.request(ts, method, path, status, rng.randint(lo, hi), user)
            if status == 201:
                w.add(ts, "INFO", SERVICE, f"event=CLAIM_SUBMITTED claimNumber=CLM-{ts:%Y%m%d}-"
                                         f"{''.join(rng.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(6))} "
                                         f"user={user} type={rng.choice(['AUTO', 'HOME', 'HEALTH'])} "
                                         f"amount={rng.randint(200, 9000)}.00")
        t += timedelta(minutes=1)


def database_outage(w: LogWriter, start: datetime, minutes: int) -> None:
    rng = w.rng
    for m in range(minutes):
        base = start + timedelta(minutes=m)
        w.add(base + timedelta(seconds=1), "WARN", HIKARI,
              "HikariPool-1 - Connection is not available, request timed out after 5000ms.", thread="HikariPool-1 housekeeper")
        for _ in range(rng.randint(6, 10)):
            ts = base + timedelta(seconds=rng.uniform(0, 60))
            path = rng.choice(["/api/claims", f"/api/claims/{rng.randint(1, 400)}", "/api/claims"])
            w.add(ts + timedelta(milliseconds=5000), "ERROR", HANDLER,
                  f'errorCode=DATABASE_UNAVAILABLE status=503 path={path} '
                  f'message="Could not open JPA EntityManager for transaction"',
                  extra=[
                      "org.springframework.transaction.CannotCreateTransactionException: Could not open JPA EntityManager for transaction",
                      "\tat org.springframework.orm.jpa.JpaTransactionManager.doBegin(JpaTransactionManager.java:466)",
                      "Caused by: java.sql.SQLTransientConnectionException: HikariPool-1 - Connection is not available, request timed out after 5000ms.",
                      "\tat com.zaxxer.hikari.pool.HikariPool.createTimeoutException(HikariPool.java:686)",
                      "Caused by: org.postgresql.util.PSQLException: Connection to db:5432 refused.",
                  ])
            w.request(ts, "GET", path, 503, rng.randint(5000, 5050), rng.choice(USERS))


def slow_listing(w: LogWriter, start: datetime, minutes: int) -> None:
    rng = w.rng
    for m in range(minutes):
        base = start + timedelta(minutes=m)
        for _ in range(rng.randint(8, 12)):
            ts = base + timedelta(seconds=rng.uniform(0, 60))
            w.request(ts, "GET", "/api/claims", 200, rng.randint(2500, 6000), rng.choice(["admin", "adjuster1", "adjuster2"]))


def brute_force(w: LogWriter, start: datetime, minutes: int) -> None:
    """Password guessing against `admin`: 5 wrong passwords (401), then the account is locked (429)."""
    rng = w.rng
    attempts = 0
    for m in range(minutes):
        base = start + timedelta(minutes=m)
        for _ in range(rng.randint(8, 14)):
            ts = base + timedelta(seconds=rng.uniform(0, 60))
            attempts += 1
            if attempts <= 5:
                w.add(ts, "WARN", AUTH, "event=LOGIN_FAILED user=admin failures=%d" % attempts)
                w.add(ts, "WARN", HANDLER, 'errorCode=INVALID_CREDENTIALS status=401 path=/api/auth/login '
                                          'message="Invalid username or password"')
                w.request(ts, "POST", "/api/auth/login", 401, rng.randint(80, 120), "admin")
            else:
                if attempts == 6:
                    w.add(ts, "WARN", AUTH, "event=ACCOUNT_LOCKED user=admin lockedForMinutes=15")
                w.add(ts, "WARN", HANDLER, 'errorCode=ACCOUNT_LOCKED status=429 path=/api/auth/login '
                                          'message="Too many failed attempts. Try again later."')
                w.request(ts, "POST", "/api/auth/login", 429, rng.randint(3, 10), "admin")


def null_pointer_bug(w: LogWriter, start: datetime, minutes: int) -> None:
    rng = w.rng
    for m in range(minutes):
        base = start + timedelta(minutes=m)
        for _ in range(rng.randint(3, 6)):
            ts = base + timedelta(seconds=rng.uniform(0, 60))
            claim_id = rng.randint(1, 400)
            path = f"/api/claims/{claim_id}/status"
            w.add(ts, "ERROR", HANDLER,
                  f'errorCode=INTERNAL_ERROR status=500 path={path} '
                  'message="Cannot invoke "java.math.BigDecimal.compareTo(java.math.BigDecimal)" because "approved" is null"',
                  extra=[
                      'java.lang.NullPointerException: Cannot invoke "java.math.BigDecimal.compareTo(java.math.BigDecimal)" because "approved" is null',
                      "\tat com.srikar.claims.service.ClaimService.validateTransitionRules(ClaimService.java:171)",
                      "\tat com.srikar.claims.service.ClaimService.changeStatus(ClaimService.java:131)",
                  ])
            w.request(ts, "POST", path, 500, rng.randint(20, 60), rng.choice(["adjuster1", "adjuster2"]))


def generate(day: datetime, seed: int) -> str:
    w = LogWriter(random.Random(seed))
    start = day.replace(hour=9, minute=0, second=0, microsecond=0)
    w.add(start - timedelta(seconds=20), "INFO", "c.s.claims.ClaimsApplication",
          "Started ClaimsApplication in 6.412 seconds (process running for 7.03)", thread="main")
    normal_traffic(w, start, start + timedelta(hours=2, minutes=30), per_minute=(5, 9))
    database_outage(w, start + timedelta(minutes=20), minutes=10)
    slow_listing(w, start + timedelta(minutes=65), minutes=10)
    brute_force(w, start + timedelta(minutes=100), minutes=5)
    null_pointer_bug(w, start + timedelta(minutes=130), minutes=10)
    return w.render()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "sample_logs" / "claims-app-sample.log"))
    parser.add_argument("--date", default="2026-11-27", help="simulated day (YYYY-MM-DD)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    text = generate(datetime.fromisoformat(args.date), args.seed)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(text, encoding="utf-8")
    print(f"Wrote {text.count(chr(10))} lines to {args.out}")


if __name__ == "__main__":
    main()
