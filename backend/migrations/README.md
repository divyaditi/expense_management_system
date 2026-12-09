# Backend and database operations

From `backend/`, install `requirements.txt` into a local virtual environment
and run `uvicorn api.main:app --no-access-log`. `GET /api/health` reports
process liveness, not database readiness. Local liveness and SPA serving work
without MySQL configured. Build and deploy the Vite application to
`frontend/dist` for same-origin serving. When adding a domain router, pass
it to the factory when constructing the exported app in `api/main.py`, for
example `app = create_app(domain_routers=(expenses_router,))`. The factory
adds the `/api/v1` prefix. Unknown `/api` URLs stay API 404s.
API docs are off by default; `EXPENSE_DOCS_ENABLED=true` enables them.

The financial records migration uses MySQL 8's `utf8mb4_0900_as_ci`
collation for category uniqueness. The database compares trimmed names
case-insensitively while preserving accent distinctions.

## Runtime settings and data boundaries

- Set `EXPENSE_ENVIRONMENT` to `local`, `staging`, or `production` explicitly
  in each deployment. Set `EXPENSE_DATABASE__HOST`, `__PORT` (default 3306),
  `__NAME`, `__USER`, `__PASSWORD`, and `__TLS_CA_FILE` (prefix every suffix
  with `EXPENSE_DATABASE`). Staging and production require database settings
  and a trusted CA file. The driver verifies the server certificate and
  hostname. Inject credentials at runtime; don't put them in URLs, command
  arguments, source, or client-visible variables.
- `EXPENSE_POOL_SIZE` (default 5) caps connections per server process with
  no overflow. `EXPENSE_POOL_TIMEOUT` (default 5 seconds) bounds lease waits.
  Size the aggregate pool across processes and replicas for the MySQL limit.
- `EXPENSE_DATABASE__READ_TIMEOUT` and `EXPENSE_DATABASE__WRITE_TIMEOUT`
  bound MySQL socket I/O. Both default to 30 seconds and accept whole
  seconds from 1 to 3600. Migration jobs can set the corresponding
  `EXPENSE_MIGRATION_DATABASE__READ_TIMEOUT` and `__WRITE_TIMEOUT`
  independently for longer operations.
- To enable finance writes, supply approved `EXPENSE_FINANCE__CURRENCY`,
  `EXPENSE_FINANCE__PRECISION`, `EXPENSE_FINANCE__CALENDAR`,
  `EXPENSE_FINANCE__TIMEZONE`, and `EXPENSE_FINANCE__CUTOVER_DATE` (ISO date),
  then explicitly set `EXPENSE_FINANCE_WRITES_ENABLED=true`. There are no
  business-value defaults. `calendar_month` is the only currently supported
  calendar shape, not a business approval. Leave writes disabled until the
  business has confirmed the settings and the schema is deployed.
- Finance commands use `Database.command()` and complete all work on its
  connection without committing independently. Only explicitly non-finance
  commands use `command(finance=False)`. Use `read_snapshot()` for related
  consistent queries against InnoDB; avoid locking reads and keep snapshots
  short. Run blocking database work in synchronous routes or offload the
  whole unit of work from an async route. Authentication and authorization
  remain the caller's responsibility.
- Provision separate local, staging, and production databases and secrets.
  For managed deployments, terminate HTTPS at the trusted ingress, keep MySQL
  private, and enable encryption at rest for the database and backups. Use
  synthetic staging data and separate least-privilege runtime and migration
  accounts. Disable raw URL/access logging at ingress and server. The app
  assigns a fresh `X-Request-ID`; internal code can use `api.errors.request_id`
  to correlate with the structured request completion event.

## Identity

- Apply the `001_identity` revision before configuring authentication.
  Roll back the application without dropping the additive identity tables;
  downgrading this revision deletes all identities and credentials.
- Apply `002_invitation_delivery` before enabling invitation email. It
  records the provider submission outcome, not inbox delivery. A null
  outcome is unconfirmed and does not authorize a resend. Rejected and
  expired invitations remain blocked until the resend policy is approved.
- Reset requests use a common acknowledgement window: the sum of the
  `EXPENSE_IDENTITY__EMAIL__RESET_DATABASE_TIMEOUT_SECONDS` database
  budget (default 2 seconds) and `EXPENSE_IDENTITY__EMAIL__TIMEOUT_SECONDS`
  provider budget. The acknowledgement does not confirm issuance.
- Set `EXPENSE_IDENTITY__ORIGIN` to the public HTTPS origin and inject a
  unique, high-entropy `EXPENSE_IDENTITY__SIGNING_KEY` (at least 32 bytes)
  per environment. Set `EXPENSE_IDENTITY__SESSION_TTL_SECONDS` to the
  approved lifetime; it has no default. Without these settings the identity
  routes cannot create or accept sessions. Use the approved operator
  workflow for owner provisioning; there is no registration endpoint.
- For browser sign-in, send JSON with a matching `Origin`. Keep the
  returned CSRF token in application memory and pass it as `X-CSRF-Token`
  for authenticated mutations. `GET /api/v1/auth/session` restores the
  account and CSRF context on reload. Browsers manage the JWT cookie.
- Protected router dependencies are `api.access.CurrentSession` for active
  accounts and `api.access.OwnerSession` for owner-only actions. Any future
  invitation or password-reset write must lock the account row before
  mutating its links or sessions, using the same lock order as revocation.

The MySQL identity integration cases are opt-in. Set
`EXPENSE_TEST_MYSQL_URL` to a `mysql+pymysql` URL with no database name on a
**disposable test server**. The test principal needs permission to create
and drop its generated schema and create triggers. The cases migrate to
`head`, exercise revocation and concurrent link redemption over separate
connections, and drop only their generated schemas. Without the URL, the
MySQL cases are skipped.

## Release runbook

1. From `backend/`, create a revision with `alembic revision -m "description"`.
   Review and fill in static upgrade/downgrade operations. This bootstrap
   owns no domain tables; add InnoDB schema changes in their owning tasks.
2. Use expand/contract schema changes so the prior application still works.
   Inspect SQL with `alembic upgrade head --sql` and exercise upgrades and
   application rollback with representative staging data. MySQL DDL can
   implicitly commit, so plan recovery from partially applied revisions.
3. Confirm a usable backup and approve the release. Inject separate
   `EXPENSE_MIGRATION_DATABASE__HOST`, `__PORT`, `__NAME`, `__USER`,
   `__PASSWORD`, and `__TLS_CA_FILE` values for the deployment job. Run one
   authorized `alembic upgrade head` job and confirm `alembic current` before
   deploying the app. Neither startup nor HTTP requests run migrations.
4. Verify liveness and a database-backed workflow in the selected environment,
   and monitor errors and latency. If needed, revert the application artifact,
   keep the compatible schema, and fix schema issues forward.

## Recovery runbook

For suspected corruption or data loss, stop writes and preserve evidence.
Have the designated operator select and authorize a restore point. Restore
into an isolated instance, validate schema and data integrity against
expected records, and get approval before redirecting traffic. Resume writes
only once the restored service and its monitoring are verified. Rehearse
restore and rollback in staging before launch. Provider, named operator,
key ownership, alert thresholds, and recovery targets remain open decisions;
this bootstrap does not provision infrastructure.
