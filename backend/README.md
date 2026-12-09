# Backend verification

The identity integration tests require a running, disposable MySQL server.
Set `EXPENSE_TEST_MYSQL_URL` in the environment that runs pytest to a
`mysql+pymysql` URL for that server, with no database name. Supply the URL
through local environment configuration or a CI secret, never a committed
credential.

The fixture creates, migrates, and drops a fresh schema per MySQL test. Use
a test-only account with permissions to create and drop those schemas and
to create triggers and read and write tables within them. The concurrency
cases also require MySQL's Performance Schema to be enabled and `SELECT`
on its `data_lock_waits`, `data_locks`, and `threads` tables. With binary
logging enabled, the disposable server may also need
`log_bin_trust_function_creators=ON` to let a non-admin create triggers.
Never point this fixture at a production server. If
`EXPENSE_TEST_MYSQL_URL` is unset, MySQL cases are skipped rather than tested
on SQLite. Set it in the validation environment when the pass-rate gate
requires every collected case to pass. Budget contention tests exercise both
write orders: expense first and budget limit first.

## Transaction audit and budget evaluation

- Apply through `005_budgets_and_alerts` before deploying the new finance
  writers. Older releases can run with the additive schema, but may not
  record budget alerts or honor the month locks. Quiesce prior writers during
  rollout; if rolling back, keep the schema and disable financial writes
  until an audit-compatible version is restored. Do not downgrade away audit
  evidence as part of an application rollback. The audit schema downgrade
  requires a live database and refuses to run while any evidence exists.
  The migration principal needs `SELECT` and `LOCK TABLES` for that check.
- `GET /api/v1/transaction-audit` denies both roles by default. Keep
  `EXPENSE_AUDIT_REVIEWER_ROLES` unset pending OQ-006 / ARC-OQ-007. After
  approval, configure only the approved roles as a JSON array. Grant the
  runtime database principal `SELECT` and `INSERT` on the audit table, not
  `UPDATE`, `DELETE`, or DDL. There is no public audit write operation.
  Successful responses use `Cache-Control: no-store`. The audit list returns
  the newest 50 events by default; set `limit` from 1 to 100. If the response
  includes `X-Next-Cursor`, pass its value as the `cursor` query parameter to
  fetch older events. Every page requires current reviewer authorization.
- The synchronous budget evaluator shares the financial write transaction and
  its reporting-month locks. Grant the runtime principal `SELECT`, `INSERT`,
  and `UPDATE` on `finance_budget` and only `SELECT` and `INSERT` on
  `finance_budget_event`. Do not purge event deduplication evidence while its
  scope and month can still trigger alerts. Schema downgrade refuses to discard
  budgets or events.
- Until ARC-OQ-009 is approved, creating a budget that would start at or above
  a threshold returns `409` without saving or emitting events. Creation with
  usage below both thresholds is valid. `GET` for a valid scope without a limit
  returns `limit: null`; the month list contains configured scopes only.
  Send `create_only: true` with `PUT` to require that no limit exists. A
  concurrent or existing limit returns `409` (`budget_limit_exists`) without
  changing it. Login and session responses include `reporting_month` in the
  configured business time zone (`null` when finance is not configured).
  Notifications are shared and read-only, with no per-user read state.

### Retention, holds, and restore

No retention interval, jurisdiction, or automatic purge is configured. Until
ARC-OQ-007 is approved, preserve audit evidence, including snapshots of
soft-deleted transactions. Once approved, enforce retention and disposition
through a separately authorized process that checks applicable holds before
deleting either live evidence or backup copies. Document the approved rules
and verify the process before enabling it. A hold suspends routine disposal
for the affected evidence and copies until formally released.

Restrict and encrypt backups and restore them into isolated instances. Before
reopening access or writes, reconcile the restored audit and finance records
against the chosen restore point, reapply the current reviewer policy and
holds, and reconcile prior approved dispositions so a restore does not
silently re-expose disposed evidence. Record the review and obtain operator
approval before promotion. These controls are release gates, not automated
retention or backup provisioning.
