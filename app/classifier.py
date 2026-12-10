"""Turns parsed log entries into typed events the detector can count."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from .parser import LogEntry


class EventKind(str, Enum):
    REQUEST = "REQUEST"   # one access-log line
    ERROR = "ERROR"       # an error/warning describing a failure


class Category(str, Enum):
    DATABASE = "DATABASE"
    SERVER_ERROR = "SERVER_ERROR"
    AUTH = "AUTH"
    VALIDATION = "VALIDATION"
    NOT_FOUND = "NOT_FOUND"
    BUSINESS_RULE = "BUSINESS_RULE"
    OTHER = "OTHER"


DB_PATTERN = re.compile(
    r"JDBC|SQLException|SQLTransientConnection|CannotCreateTransaction|DataAccessResource|"
    r"HikariPool|Connection refused|Connection is not available|PSQLException|database",
    re.IGNORECASE,
)

ERROR_CODE_CATEGORY = {
    "DATABASE_UNAVAILABLE": Category.DATABASE,
    "INTERNAL_ERROR": Category.SERVER_ERROR,
    "UNAUTHORIZED": Category.AUTH,
    "INVALID_CREDENTIALS": Category.AUTH,
    "ACCOUNT_LOCKED": Category.AUTH,
    "CONCURRENT_MODIFICATION": Category.BUSINESS_RULE,
    "PAYLOAD_TOO_LARGE": Category.VALIDATION,
    "INVALID_DOCUMENT": Category.VALIDATION,
    "DOCUMENT_NOT_FOUND": Category.NOT_FOUND,
    "ACCESS_DENIED": Category.AUTH,
    "VALIDATION_FAILED": Category.VALIDATION,
    "MALFORMED_REQUEST": Category.VALIDATION,
    "METHOD_NOT_ALLOWED": Category.VALIDATION,
    "UNSUPPORTED_MEDIA_TYPE": Category.VALIDATION,
    "ENDPOINT_NOT_FOUND": Category.NOT_FOUND,
    "CLAIM_NOT_FOUND": Category.NOT_FOUND,
    "USER_NOT_FOUND": Category.NOT_FOUND,
    "INVALID_STATUS_TRANSITION": Category.BUSINESS_RULE,
    "BUSINESS_RULE_VIOLATION": Category.BUSINESS_RULE,
    "USERNAME_TAKEN": Category.BUSINESS_RULE,
}


@dataclass(frozen=True)
class Event:
    timestamp: datetime
    kind: EventKind
    category: Category | None = None
    status: int | None = None
    duration_ms: int | None = None
    path: str | None = None
    error_code: str | None = None
    user: str | None = None
    exception: str | None = None
    raw: str = ""


def classify(entry: LogEntry) -> Event | None:
    """Return an Event for lines that matter to monitoring, or None to ignore the line."""
    f = entry.fields

    # 1) Access-log line written by RequestLoggingFilter.
    if "method" in f and "status" in f and "durationMs" in f:
        return Event(
            timestamp=entry.timestamp,
            kind=EventKind.REQUEST,
            status=entry.int_field("status"),
            duration_ms=entry.int_field("durationMs"),
            path=f.get("path"),
            user=f.get("user"),
            raw=entry.raw,
        )

    # 2) Structured error line written by GlobalExceptionHandler.
    if "errorCode" in f:
        code = f["errorCode"]
        exception = entry.exception_types[0] if entry.exception_types else None
        category = ERROR_CODE_CATEGORY.get(code, Category.OTHER)
        if category is Category.SERVER_ERROR and _looks_like_database(entry):
            category = Category.DATABASE
        return Event(
            timestamp=entry.timestamp,
            kind=EventKind.ERROR,
            category=category,
            status=entry.int_field("status"),
            path=f.get("path"),
            error_code=code,
            exception=exception,
            raw=entry.raw,
        )

    # 3) Any other ERROR line (framework errors, connection pool failures, ...).
    if entry.level == "ERROR":
        exception = entry.exception_types[0] if entry.exception_types else None
        category = Category.DATABASE if _looks_like_database(entry) else Category.SERVER_ERROR
        return Event(
            timestamp=entry.timestamp,
            kind=EventKind.ERROR,
            category=category,
            exception=exception,
            raw=entry.raw,
        )

    return None


def _looks_like_database(entry: LogEntry) -> bool:
    return bool(DB_PATTERN.search(entry.message)) or any(DB_PATTERN.search(line) for line in entry.continuation)
