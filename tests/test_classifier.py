from app.classifier import Category, EventKind, classify
from app.parser import parse_line, parse_lines
from tests.conftest import access, error


def one(line):
    return classify(parse_line(line))


def test_access_line_becomes_request_event():
    e = one(access("2026-11-27T09:00:00.000", status=503, duration=5000, path="/api/claims/5", user="admin"))
    assert e.kind is EventKind.REQUEST
    assert (e.status, e.duration_ms, e.path, e.user) == (503, 5000, "/api/claims/5", "admin")


def test_error_codes_map_to_categories():
    cases = {
        "DATABASE_UNAVAILABLE": Category.DATABASE,
        "INTERNAL_ERROR": Category.SERVER_ERROR,
        "ACCESS_DENIED": Category.AUTH,
        "VALIDATION_FAILED": Category.VALIDATION,
        "CLAIM_NOT_FOUND": Category.NOT_FOUND,
        "ENDPOINT_NOT_FOUND": Category.NOT_FOUND,
        "METHOD_NOT_ALLOWED": Category.VALIDATION,
        "INVALID_STATUS_TRANSITION": Category.BUSINESS_RULE,
        "SOMETHING_NEW": Category.OTHER,
    }
    for code, category in cases.items():
        e = one(error("2026-11-27T09:00:00.000", code, 500))
        assert e.kind is EventKind.ERROR
        assert e.category is category, code
        assert e.error_code == code


def test_internal_error_with_database_stack_trace_is_database():
    lines = [
        error("2026-11-27T09:00:00.000", "INTERNAL_ERROR", 500, message="could not execute statement"),
        "org.springframework.dao.DataAccessResourceFailureException: could not execute statement",
        "Caused by: org.postgresql.util.PSQLException: Connection refused",
    ]
    e = classify(next(parse_lines(lines)))
    assert e.category is Category.DATABASE
    assert e.exception == "org.springframework.dao.DataAccessResourceFailureException"


def test_plain_error_lines_are_classified_by_content():
    hikari = "2026-11-27T09:00:00.000 ERROR [pool] com.zaxxer.hikari.pool.HikariPool - HikariPool-1 - Connection is not available"
    other = "2026-11-27T09:00:00.000 ERROR [main] o.a.c.c.ContainerBase - Servlet failed to start"
    assert one(hikari).category is Category.DATABASE
    assert one(other).category is Category.SERVER_ERROR


def test_ordinary_info_and_warn_lines_are_ignored():
    assert one("2026-11-27T09:00:00.000 INFO  [main] c.s.claims.ClaimsApplication - Started ClaimsApplication") is None
    assert one("2026-11-27T09:00:00.000 WARN  [pool] com.zaxxer.hikari.pool.HikariPool - slow housekeeping") is None
