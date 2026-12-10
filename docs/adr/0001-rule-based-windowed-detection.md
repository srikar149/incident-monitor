# 0001: Rule-based detection over fixed time windows

**Status:** Accepted

## Context
The monitor has to turn thousands of log lines into a few actionable incidents. Each decision must be explainable to an on-call engineer ("why did this fire?") and tunable without code changes.

## Decision
- Every parsed log line becomes a typed event: `REQUEST` (status, latency) or `ERROR` (category from the `errorCode` and the stack trace).
- Events are grouped into **5-minute tumbling windows keyed by the log timestamp**, not the wall clock. Replaying an old log therefore gives exactly the same result as watching it live, which makes detection testable.
- Rules live in `rules.yaml` and use four metric types: `category_count`, `status_count`, `status_rate` and `p95_duration_ms`.
  - Rate and latency rules need a minimum number of requests (`min_requests`), so 1 failure out of 2 requests at 3 a.m. isn't a "50% error rate".
- Each rule carries its own severity (P1–P4) and a runbook ID.

## Consequences
- **Good:** deterministic and explainable. Each incident stores the rule, the measured value, the threshold and sample evidence lines. Thresholds change in YAML without a deploy.
- **Trade-off:** static thresholds don't adapt to traffic patterns (weekday vs night). Anomaly detection (for example a rolling z-score against the same hour last week) is a possible extension once there's enough history.
- **Trade-off:** tumbling windows can split a burst across two windows. Sliding windows would catch that, at a higher compute cost.
