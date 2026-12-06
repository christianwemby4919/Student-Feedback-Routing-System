# Technical guide

## Workflow and data flow

1. Flutter Web signs a demo account into the same-origin Python API. The API verifies the generated scrypt hash and issues a short-lived token. The browser holds the token in memory.
2. The student submits a category and message. The server validates them, resolves the category to its office, and records the case and its first audit event in one SQLite transaction.
3. The office coordinator opens the assigned queue to acknowledge, respond, and close. The status transition and audit event are written together. Reviewers are read-only. Students see their own records and responses.
4. A polling worker records delivery outcomes and schedules bounded retries. It records a reminder and an escalation for unresolved cases when the thresholds are reached. The administrator sees the audit activity and can resolve a failed delivery after manual handling.
5. Scoped summaries aggregate category and case counts. The case list displays its latest 200 records. Audit activity displays the latest 100 events. Case history lists the events for the chosen record.

## Design decisions

| Decision | Why it fits the prototype | Operational limit |
|---|---|---|
| SQLite instead of a managed database | Setup has no separate database service and a single backup is straightforward. | One process serializes database operations. Reassess throughput and migration before multi-instance operation. |
| Polling worker instead of an external queue | Timestamps, state, and bounded retries persist locally and can resume after restart. | Notifications are simulated. Live transport would require an outbox strategy and idempotent provider integration. |
| Server-assigned accounts and office scope | A client can submit feedback without choosing the role or office it receives. | Static demo identities and in-memory sessions do not cover institutional onboarding or SSO. |
| HTTPS on a trusted test certificate | The API and browser share one protected origin during the controlled test. | A deployment would require managed TLS and a documented renewal process. |
| scrypt password hashing and bearer tokens | Account passwords are stored as slow salted hashes. API session credentials expire. | SQLite contains feedback in plaintext. Use fictional data in this prototype. A real deployment would need a data classification and retention decision. |

## Maintenance

Run the sample workflow and recheck account/office scoping, response sequencing, bounded retry, and the restore procedure after dependency or schema changes. Confirm the case and audit tables survive each upgrade. Archive dated evidence with the tested version and environment. Restrict access to local data and config, prune test data according to the course plan, and rotate demo credentials for shared workshops. Re-evaluate authentication, operational logging, real notifications, and privacy controls before any pilot with actual records.
