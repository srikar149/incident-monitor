# 0003: Pluggable log sources (local file and CloudWatch Logs)

**Status:** Accepted

## Context
Locally and in docker compose, the claims app writes `logs/claims-app.log`. On AWS ECS Fargate, containers have no shared disk; logs go to CloudWatch Logs through the `awslogs` driver.

## Decision
- **File source:** tails the file by byte offset stored in the `scan_state` table. Only complete lines are read, so a half-written line waits for the next scan. If the file shrinks (rotation or truncation), reading restarts from the beginning.
- **CloudWatch source:** `FilterLogEvents` on the API's log group, with pagination. The checkpoint is the last event timestamp (ms) in the same `scan_state` table. The first run looks back a configurable number of minutes.
- On ECS, `awslogs-multiline-pattern` (a line starting with a timestamp) keeps each Java stack trace in one CloudWatch event. The monitor splits events into lines, and the same parser folds the stack trace back into its entry.
- Both sources feed the same `ingest_lines` path, so detection logic is identical everywhere.

## Consequences
- **Good:** one detection engine for laptop, Docker and AWS. The CloudWatch source is tested with botocore's `Stubber` (no AWS account needed).
- **Trade-off:** checkpointing by timestamp can, in rare cases, miss an event written with the same millisecond as the checkpoint after the scan. For production volume, a subscription filter → Kinesis/Lambda push model would be both lower-latency and exactly-once.
- **Least privilege:** the monitor's IAM role can only call `logs:FilterLogEvents` on the API's log group.
