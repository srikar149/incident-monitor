"""Parses the Spring Boot log format used by the Claims Management System.

Line format (see logback-spring.xml in the claims app):
    2026-11-28T14:03:11.512 INFO  [http-nio-8080-exec-1] c.s.c.config.RequestLoggingFilter - key=value key="quoted value" ...

Lines that do not start with a timestamp (stack-trace frames, "Caused by:" lines) are attached to the
previous entry as continuation lines.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Iterator

LINE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?)\s+"
    r"(?P<level>TRACE|DEBUG|INFO|WARN|ERROR)\s+"
    r"\[(?P<thread>[^\]]*)\]\s+"
    r"(?P<logger>\S+)\s+-\s+"
    r"(?P<message>.*)$"
)
KV_RE = re.compile(r'(\w+)=("(?:[^"\\]|\\.)*"|\S+)')
EXCEPTION_RE = re.compile(r"^(?:Caused by:\s*)?([a-zA-Z_$][\w$]*(?:\.[a-zA-Z_$][\w$]*)+(?:Exception|Error))\b")


@dataclass
class LogEntry:
    timestamp: datetime
    level: str
    thread: str
    logger: str
    message: str
    fields: dict[str, str] = field(default_factory=dict)
    continuation: list[str] = field(default_factory=list)

    @property
    def raw(self) -> str:
        head = f"{self.timestamp.isoformat(timespec='milliseconds')} {self.level} [{self.thread}] {self.logger} - {self.message}"
        return "\n".join([head, *self.continuation])

    @property
    def exception_types(self) -> list[str]:
        """Exception class names found in the stack trace, outermost first."""
        found = []
        for line in self.continuation:
            m = EXCEPTION_RE.match(line.strip())
            if m and m.group(1) not in found:
                found.append(m.group(1))
        return found

    def int_field(self, name: str) -> int | None:
        value = self.fields.get(name)
        if value is None:
            return None
        try:
            return int(value)
        except ValueError:
            return None


def parse_fields(message: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for key, value in KV_RE.findall(message):
        if value.startswith('"') and value.endswith('"') and len(value) >= 2:
            value = value[1:-1].replace('\\"', '"')
        fields.setdefault(key, value)
    return fields


def parse_line(line: str) -> LogEntry | None:
    m = LINE_RE.match(line.rstrip("\r\n"))
    if not m:
        return None
    try:
        ts = datetime.fromisoformat(m.group("ts"))
    except ValueError:
        return None
    message = m.group("message")
    return LogEntry(
        timestamp=ts,
        level=m.group("level"),
        thread=m.group("thread"),
        logger=m.group("logger"),
        message=message,
        fields=parse_fields(message),
    )


def parse_lines(lines: Iterable[str]) -> Iterator[LogEntry]:
    """Yield entries, folding continuation lines (stack traces) into the preceding entry."""
    current: LogEntry | None = None
    for line in lines:
        entry = parse_line(line)
        if entry is not None:
            if current is not None:
                yield current
            current = entry
        elif current is not None and line.strip():
            current.continuation.append(line.rstrip("\r\n"))
        # Lines before the first entry (or blank lines) are ignored.
    if current is not None:
        yield current
