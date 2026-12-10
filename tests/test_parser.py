from datetime import datetime

from app.parser import parse_fields, parse_line, parse_lines
from tests.conftest import access


def test_parses_access_line():
    entry = parse_line(access("2026-11-27T09:00:01.511", status=201, duration=42, method="POST"))
    assert entry.timestamp == datetime(2026, 11, 27, 9, 0, 1, 511000)
    assert entry.level == "INFO"
    assert entry.thread == "http-nio-8080-exec-1"
    assert entry.logger == "c.s.c.config.RequestLoggingFilter"
    assert entry.fields["method"] == "POST"
    assert entry.int_field("status") == 201
    assert entry.int_field("durationMs") == 42


def test_quoted_values_keep_spaces():
    fields = parse_fields('errorCode=CLAIM_NOT_FOUND status=404 message="Claim 9 was not found"')
    assert fields == {"errorCode": "CLAIM_NOT_FOUND", "status": "404", "message": "Claim 9 was not found"}


def test_non_numeric_int_field_is_none():
    entry = parse_line(access("2026-11-27T09:00:01.511").replace("status=200", "status=abc"))
    assert entry.int_field("status") is None
    assert entry.int_field("missing") is None


def test_rejects_lines_that_are_not_log_entries():
    assert parse_line("\tat com.example.Foo.bar(Foo.java:10)") is None
    assert parse_line("random text") is None
    assert parse_line("") is None


def test_stack_trace_lines_attach_to_previous_entry():
    lines = [
        "noise before the first entry",
        "2026-11-27T09:20:11.457 ERROR [exec-8] c.s.c.exception.GlobalExceptionHandler - errorCode=DATABASE_UNAVAILABLE status=503",
        "org.springframework.transaction.CannotCreateTransactionException: Could not open JPA EntityManager",
        "\tat org.springframework.orm.jpa.JpaTransactionManager.doBegin(JpaTransactionManager.java:466)",
        "Caused by: java.sql.SQLTransientConnectionException: HikariPool-1 - Connection is not available",
        "",
        access("2026-11-27T09:20:12.000"),
    ]
    entries = list(parse_lines(lines))
    assert len(entries) == 2
    first = entries[0]
    assert len(first.continuation) == 3
    assert first.exception_types == [
        "org.springframework.transaction.CannotCreateTransactionException",
        "java.sql.SQLTransientConnectionException",
    ]
    assert "Caused by" in first.raw


def test_sample_log_parses_completely(sample_lines):
    entries = list(parse_lines(sample_lines))
    assert len(entries) > 1000
    assert all(e.timestamp.date().isoformat() == "2026-11-27" for e in entries)
