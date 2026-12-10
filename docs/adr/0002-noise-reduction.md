# 0002: Symptom suppression, grouping and idempotent alerts

**Status:** Accepted

## Context
The first replay of the sample log produced too many incidents. A database outage also fired the 5xx-rate rule and the latency rule; a brute-force attack also fired the 4xx-rate rule; and two unrelated 5xx episodes two hours apart merged into one incident. Alert fatigue makes on-call engineers ignore pages, so the monitor needs to page once per real problem.

## Decision
1. **Symptom suppression:** a rule can declare `suppressed_by: [rule_ids]`. If a root-cause rule fires in the same window, the symptom rule's alert is dropped. Examples: `server_error_rate` and `slow_responses` are suppressed by `database_errors`; `client_error_rate` is suppressed by `auth_failures`.
2. **Grouping:** a new alert for the same rule attaches to the active incident if it's within `incident_grouping_minutes` (30) of the incident's last sighting; otherwise a new incident opens.
3. **Escalation:** if a grouped alert is more severe, the incident is escalated and a new notification is sent.
4. **Idempotency:** a unique `(rule_id, window_start)` constraint means re-scanning the same logs never double-counts or re-notifies.
5. **Notifications** go out only for P1/P2 by default.

## Consequences
- **Good:** the replay of the four simulated scenarios produces exactly four incidents, one per real problem.
- **Trade-off:** suppression relationships are configured by hand. A wrong `suppressed_by` could hide a genuinely separate problem in the same window, so they're reviewed in `rules.yaml` like code and covered by tests.
