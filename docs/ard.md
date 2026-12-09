# Architecture Requirements Document (ARD)

## Document Metadata

- **Product/Application:** Small Business Expense and Budget Tracker (working title)
- **Document ID:** ARD-EXPENSE-TRACKER
- **Version:** Draft v1
- **Status:** Draft
- **Architecture Owner:** TBD (ARC-OQ-001)
- **Contributors:** TBD (ARC-OQ-001)
- **Last Updated:** TBD (ARC-OQ-001)
- **Reference PRD:** `PRD.md`

---

## 1. Architecture Summary

Deploy one modular Python FastAPI application and a React, HTML, CSS, and Bootstrap frontend on managed application hosting, backed by managed MySQL on the same cloud provider. Serve the UI and API from one HTTPS origin. MySQL is the system of record for shared financial records, accounts, sessions, audit history, and in-app alerts. The application writes financial changes and any resulting alerts in the same database transaction; no separate worker is required. A managed transactional email provider handles staff invitations and password recovery, not budget alerts.

The architecture prioritizes correct monthly figures, immediate staff access revocation on the next protected request, and recovery that a small business can verify. The cloud provider remains undecided. Launch requires acceptance of all Must requirements, confirmation of applicable retention and deletion rules, and a monthly reporting run validated by the owner and finance staff. The product success target is at least 50% less preparation time for equivalent monthly reporting work.

## 2. Architecture Drivers

- PRD-FR-001, PRD-FR-002, PRD-NFR-001 — Owner-controlled invitations and access; backend JWT validation and role enforcement; revoked staff cannot reuse an existing session.
- PRD-FR-003, PRD-FR-004, PRD-FR-005 — Manual shared transaction entry, category management, and attributable edit and deletion history.
- PRD-FR-006, PRD-FR-009 — Monthly dashboard, report, and CSV figures use the same business rules and exclude deleted entries.
- PRD-FR-007, PRD-FR-008 — Calculate business-wide and category budget usage independently; generate in-app alerts at 80% and 100%.
- PRD-NFR-002, PRD-NFR-003, PRD-NFR-004 — Validate launch and growth performance, concurrent correctness, and usability of core workflows.
- PRD-NFR-005 — Confirm and enforce legal and contractual retention and deletion rules before launch.
- CON-001, CON-002, CON-003, CON-004 — Mandated technology stack, one business and currency, manual entry without historical migration, and a validated monthly reporting run before launch.

## 3. Architecture Principles

1. Compute financial figures from authoritative MySQL records and shared calculation rules rather than separate UI or export calculations.
2. Commit financial changes, required audit history, and resulting alerts together; enforce access on the server rather than trusting browser state.
3. Reuse established repository and platform patterns where appropriate.
4. Keep presentation, orchestration, domain, integration, and persistence concerns separated.

## 4. System Context

### 4.1 Actors

- **Business owner** — Manages staff invitations and access; shares transaction, category, budget, dashboard, and reporting workflows with finance staff.
- **Finance staff** — Accept invitations, manage shared financial records and budgets, review in-app alerts, and generate reports and CSV files. Cannot administer access.
- **Designated operator** — Receives operational alerts and coordinates rollback or recovery. Production access is separate from application roles; named owner TBD (ARC-OQ-001).

### 4.2 External Systems

| ID | System | Purpose | Interface | Owner |
|---|---|---|---|---|
| EXT-001 | Managed cloud platform | Hosts application, private managed MySQL, backups, secrets, and operational monitoring | Cloud management APIs; private MySQL connection over TLS | Business cloud account; designated operator TBD (ARC-OQ-001, ARC-OQ-002) |
| EXT-002 | Managed transactional email | Delivers invitation and password reset links | Provider HTTPS API (assumption; ARC-OQ-003) | Business configures sender and credentials; delivery provider TBD (ARC-OQ-003) |
| EXT-003 | Staff spreadsheet software | Opens downloaded monthly reports; no live connection to the application | CSV file | Business owner and finance staff |

## 5. Technology Stack

| Layer | Technology | Version/Constraint | Rationale |
|---|---|---|---|
| Frontend | React, HTML, CSS, Bootstrap | Repository-supported React stack; exact versions TBD (ARC-OQ-004) | Mandated UI stack; supports shared entry and reporting workflows |
| Backend | Python, FastAPI | Repository-supported FastAPI stack; exact versions TBD (ARC-OQ-004) | Mandated backend stack; one deployable with domain modules |
| Data | Managed MySQL | Transactional InnoDB tables (proposed); engine version TBD (ARC-OQ-002, ARC-OQ-004) | Supports atomic financial mutations, relational constraints, and managed recovery |
| Hosting | Managed application hosting and managed MySQL on one cloud provider | Provider, service tiers, region, and operating budget TBD (ARC-OQ-002) | Limits infrastructure maintenance for a small business |
| Authentication | JWT in secure HttpOnly cookies with MySQL-backed account and session checks | Library and token lifetimes TBD (ARC-OQ-004, ARC-OQ-005) | Protects browser token storage and supports server-side revocation |
| Infrastructure as code | Terraform | Define managed staging and production after provider selection; supported versions TBD (ARC-OQ-004) | Reproducible cloud environments |

## 6. Logical Architecture

### 6.1 Components

All backend components below are modules of the same FastAPI deployable. Repository areas are TBD pending repository layout confirmation (ARC-OQ-004).

#### COMP-001 — Web UI

- **Responsibility:** Render onboarding, owner administration, financial entry, dashboard, budgets, reports, and in-app notifications.
- **Inputs:** User actions and same-origin API responses.
- **Outputs:** Validated form feedback, charts and accessible summaries, and requests to download CSV files.
- **Dependencies:** React, Bootstrap, COMP-002 through COMP-005 via the API.
- **Repository Area:** TBD (ARC-OQ-004).

#### COMP-002 — Identity and Access

- **Responsibility:** Manage invitations, sign-in, session checks, account revocation, and password recovery. Provide authorization checks to all protected modules.
- **Inputs:** Credentials, owner actions, cookies, and one-time links.
- **Outputs:** Authenticated session, access decision, account state change, or invitation/reset delivery request.
- **Dependencies:** COMP-006 and COMP-007.
- **Repository Area:** TBD (ARC-OQ-004).

#### COMP-003 — Transactions, Categories, and Audit

- **Responsibility:** Validate and persist manual entries and categories; capture required edit and deletion history.
- **Inputs:** Authorized transaction/category commands and expected record versions for edits and deletes (proposed).
- **Outputs:** Saved records or validation/conflict errors; audit records; affected date and category scopes for budget evaluation.
- **Dependencies:** COMP-002, COMP-004, COMP-006.
- **Repository Area:** TBD (ARC-OQ-004).

#### COMP-004 — Budgets and Alerts

- **Responsibility:** Manage monthly limits, evaluate current usage, record each triggered threshold once per budget per month, and expose alerts to both roles.
- **Inputs:** Budget changes and affected expense scopes from transaction mutations.
- **Outputs:** Current usage, persisted threshold events, and the in-app alert list.
- **Dependencies:** COMP-002 and COMP-006; uses the same expense aggregation rules as COMP-005.
- **Repository Area:** TBD (ARC-OQ-004).

#### COMP-005 — Dashboard and Reporting

- **Responsibility:** Calculate monthly income, spending, category charts, and budget usage; generate monthly report and CSV output from shared calculations.
- **Inputs:** Authorized month selection and configured reporting rules.
- **Outputs:** Monthly read models and downloadable CSV.
- **Dependencies:** COMP-002, COMP-004, COMP-006.
- **Repository Area:** TBD (ARC-OQ-004).

#### COMP-006 — MySQL Persistence

- **Responsibility:** Own database access, schema migrations, transactions, constraints, and consistent reads.
- **Inputs:** Queries, mutations, and versioned migrations.
- **Outputs:** Durable state, consistent read snapshots, and conflict or failure results.
- **Dependencies:** Managed MySQL in EXT-001.
- **Repository Area:** TBD (ARC-OQ-004).

#### COMP-007 — Transactional Email Adapter

- **Responsibility:** Isolate provider-specific invitation and password reset delivery.
- **Inputs:** Recipient, approved message type, and time-limited link.
- **Outputs:** Provider acceptance status or sanitized failure result; no guarantee of inbox delivery.
- **Dependencies:** EXT-002.
- **Repository Area:** TBD (ARC-OQ-004).

### 6.2 Data Flow

1. The owner requests an invitation. COMP-002 persists a credential verifier and calls COMP-007 after committing it. The invited user redeems the link to set a password. Sign-in issues a JWT cookie backed by an active session. Each protected request validates the JWT, CSRF proof where applicable, and current account, session, and role state.
2. An authorized financial mutation validates inputs and, under the proposed locking design, serializes writes for affected spending months in a consistent lock order. It then writes the change and its required audit record, evaluates prior and resulting usage against applicable budgets, and inserts any new alert events before committing. Date or category changes recalculate the old and new scopes. A failure rolls back the entire mutation.
3. The dashboard, report, and CSV query the same active entries and aggregation rules for the selected month. Each response uses a consistent database view. Separate requests may show updated figures if a committed edit occurs between them; the CSV and in-app report agree for equivalent input data.
4. Both roles read persisted budget alerts through the in-app interface. No budget operation calls email. Recovery uses a time-limited reset link; successful redemption replaces the password and invalidates all existing sessions together.

## 7. Architecture Decisions

### ARD-DEC-001 — Single deployable on managed cloud services

- **Status:** Accepted
- **Related Requirements:** PRD-FR-001, PRD-FR-009, PRD-NFR-002, PRD-NFR-003

**Decision**

Use a modular FastAPI application with same-origin React delivery and managed MySQL on one cloud provider. Do not run a separate worker. Keep the design provider-neutral while the business confirms its account, region, and budget.

**Rationale**

One deployable and one transactional store minimize operational overhead and allow finance modules to share consistent data without inter-service coordination.

**Consequences**

- Scale the application as a unit, with connection use constrained by the managed database. The application must not depend on instance-local session state.
- The deployment details and service capacity cannot be finalized until the provider is selected.

**Alternatives Considered**

- Self-managed infrastructure adds maintenance and recovery work; separately deployed services or workers add coordination that launch scope does not require.

### ARD-DEC-002 — Cookie JWTs with server-side revocation

- **Status:** Accepted
- **Related Requirements:** PRD-FR-001, PRD-FR-002, PRD-NFR-001

**Decision**

Carry JWTs in secure HttpOnly cookies on the same origin, protect state-changing requests against CSRF, and check current account and session status and role on every protected request. Password reset invalidates all sessions. Use managed email for invitation and reset links.

**Rationale**

The browser does not need access to the token, and authorization can change before JWT expiry.

**Consequences**

- Protected requests require a live authoritative check; do not cache authorization in a way that delays revocation.
- Email delivery failures are handled by the account workflow, not by a background worker. Provider retry and resend rules remain open.

**Alternatives Considered**

- In-memory bearer JWTs require renewed sign-in on reload or expiry under the alternative considered. Stateless cookies alone cannot meet next-request revocation.

### ARD-DEC-003 — Atomic budget alerts and monthly deduplication

- **Status:** Accepted
- **Related Requirements:** PRD-FR-003, PRD-FR-005, PRD-FR-007, PRD-FR-008

**Decision**

Persist the source mutation and any triggered threshold events in the same MySQL transaction. If one change reaches both thresholds, record both. Emit each threshold once per stable budget scope per month, even if the limit changes or spending falls and rises again. Use business-wide and category scope identities independently.

**Rationale**

An alert must describe committed financial state and remain unique even under concurrent writes or retries.

**Consequences**

- The proposed implementation uses serialization for writes affecting a common month and a database uniqueness constraint on month, normalized scope, and threshold. Limit edits must not reset that identity.
- Alert write failures fail the source mutation. Budget creation against existing spending and budget removal semantics remain open (ARC-OQ-009).

**Alternatives Considered**

- Post-commit alert generation can lose events; read-time warnings cannot preserve the same event history; repeat notifications can create noise after routine corrections.

### ARD-DEC-004 — Authoritative financial records and shared monthly calculations

- **Status:** Proposed
- **Related Requirements:** PRD-FR-003, PRD-FR-004, PRD-FR-005, PRD-FR-006, PRD-FR-007, PRD-FR-009, PRD-NFR-005

**Decision**

Use MySQL as the single source of truth. Use fixed-point decimal values, stable category references, and one shared definition of active monthly income and spending. Preserve the required before/after or deleted values in audit history; exclude deleted entries from active queries. Record version checks are proposed to prevent stale edits from silently overwriting another user's change.

**Rationale**

Shared rules prevent rounding drift and discrepancies between budgets, dashboard, reports, and exports.

**Consequences**

- Currency precision, transaction fields, and period and retention rules must be settled before feature acceptance.
- Initial reporting uses indexed MySQL queries rather than asynchronously refreshed totals; launch and growth load tests determine whether query or index changes are needed.

**Alternatives Considered**

- Separate report storage or background aggregation introduces synchronization and reconciliation work without a demonstrated launch need.

### ARD-DEC-005 — Backward-compatible schema releases

- **Status:** Accepted
- **Related Requirements:** PRD-NFR-003, PRD-NFR-005

**Decision**

Use separate managed staging and production environments with local development. Define cloud infrastructure in Terraform once the provider is chosen. Keep schema changes compatible with the prior application version so application rollback does not restore MySQL; fix schema issues forward.

**Rationale**

A failed application release should not force the business to discard financial changes committed after deployment.

**Consequences**

- Stage incompatible schema transitions across releases. Test the prior version against the migrated schema and defer destructive cleanup until it no longer blocks rollback.
- Use backup restoration for disaster recovery, not as the normal application rollback mechanism.

**Alternatives Considered**

- Reversing migrations or restoring a pre-release backup can require downtime and can discard newer records.

## 8. API and Integration Architecture

Operation names and `/api/v1` are proposed contract shapes, not existing routes. Detailed contracts remain TBD (ARC-OQ-004, ARC-OQ-005, ARC-OQ-006, ARC-OQ-009, ARC-OQ-012).

### ARD-API-001 — Identity and staff administration

- **Type:** REST
- **Operation/Topic:** `POST /api/v1/auth/{login,logout,accept-invitation,request-reset,reset}`; `GET /api/v1/admin/staff`; `POST /api/v1/admin/invitations`; `POST /api/v1/admin/staff/{id}/revoke`.
- **Provider:** COMP-002
- **Consumers:** COMP-001
- **Authentication:** JWT and current session for protected operations; owner role for administration; CSRF protection for state changes; one-time credential for redemption.
- **Versioning:** Major version in path; incompatible changes use a new version.

**Request/Input Contract**

Credentials, email addresses, one-time link credentials, new passwords, or staff IDs as applicable. Validate server-side; submit secrets in request bodies, not in protected API query strings.

**Response/Output Contract**

Session cookie and minimum account state, sanitized staff/invitation status, or generic reset acknowledgement. Never return password hashes or credential verifiers.

**Error Handling**

Return unauthenticated or forbidden responses as appropriate; make reset-request responses independent of account existence. Invalid, expired, or used links cannot mutate account state. Repeated revocation leaves the account revoked. Do not automatically replay invitation or reset issuance after an ambiguous email result; resend behavior is TBD (ARC-OQ-005).

### ARD-API-002 — Transactions, categories, and audit

- **Type:** REST
- **Operation/Topic:** `GET|POST /api/v1/transactions`; `PATCH|DELETE /api/v1/transactions/{id}`; `GET|POST /api/v1/categories`; `PATCH /api/v1/categories/{id}`; `GET /api/v1/transaction-audit`.
- **Provider:** COMP-003
- **Consumers:** COMP-001
- **Authentication:** JWT and active session; CSRF for changes; audit access restricted by the policy in ARC-OQ-007.
- **Versioning:** Major version in path.

**Request/Input Contract**

Transaction type, transaction date, exact decimal amount, applicable category, and remaining fields from ARC-OQ-006. Update and delete carry an expected version under the proposed concurrency control.

**Response/Output Contract**

Active records and categories; authorized audit results include actor, time, operation, and changed or deleted values. Represent money without binary floating-point rounding.

**Error Handling**

Return field validation errors and explicit conflicts for stale writes. Roll back failed mutations, including audit and alert writes. Do not automatically replay a create after an ambiguous response; refresh records before retrying unless an idempotency contract is adopted (ARC-OQ-004).

### ARD-API-003 — Budgets and in-app notifications

- **Type:** REST
- **Operation/Topic:** `GET|PUT /api/v1/budgets/{month}/{scope}`; `GET /api/v1/notifications`.
- **Provider:** COMP-004
- **Consumers:** COMP-001
- **Authentication:** JWT and active session for both roles; CSRF for changes.
- **Versioning:** Major version in path.

**Request/Input Contract**

Reporting month, business-wide or category scope, and a valid spending limit in the configured currency.

**Response/Output Contract**

Budget limit and usage; alert identifier, budget scope, month, threshold, and event time. Read-state behavior, if needed, is TBD (ARC-OQ-009).

**Error Handling**

Reject invalid scope, period, or limit. Preserve threshold uniqueness across repeated writes. Roll back if alert persistence fails. Do not send email.

### ARD-API-004 — Dashboard, reports, and CSV export

- **Type:** REST
- **Operation/Topic:** `GET /api/v1/dashboard/{month}`; `GET /api/v1/reports/{month}`; `GET /api/v1/reports/{month}/csv`.
- **Provider:** COMP-005
- **Consumers:** COMP-001; downloaded CSV is opened in EXT-003.
- **Authentication:** JWT and active session for all outputs, including download.
- **Versioning:** Major version in path; CSV column changes are treated as contract changes.

**Request/Input Contract**

Selected reporting month. Currency and reporting rules come from business configuration.

**Response/Output Contract**

Month, currency, income and expense totals, and category spending; dashboard adds budget usage. An empty month returns zero totals and an empty breakdown. CSV identifies the same month and agrees with the in-app figures for the same committed data. Detailed CSV schema is TBD (ARC-OQ-012).

**Error Handling**

Reject malformed month inputs and unauthorized requests. Reads can be retried. Do not present a failed or incomplete download as a successful export.

### ARD-API-005 — Managed transactional email

- **Type:** REST (assumption; ARC-OQ-003)
- **Operation/Topic:** Provider send-message endpoint; exact contract TBD (ARC-OQ-003).
- **Provider:** EXT-002
- **Consumers:** COMP-007
- **Authentication:** Managed provider credential stored outside application code.
- **Versioning:** Pin the supported provider API version once selected (ARC-OQ-003).

**Request/Input Contract**

Recipient, verified sender, invitation or reset template, and a time-limited application link. Do not include financial data.

**Response/Output Contract**

Provider acceptance or failure, with a non-secret reference for operational diagnosis where available.

**Error Handling**

Bound network waits, sanitize failures, and distinguish provider acceptance from inbox delivery. Retry ambiguous sends only under the approved provider idempotency and resend policy (ARC-OQ-003, ARC-OQ-005).

## 9. Data Architecture

The classifications below are proposed (assumption; ARC-OQ-007). Approved retention, holds, and deletion rules must govern production records and their backup copies; classification does not set a retention period.

### DATA-001 — Accounts, sessions, and link credentials

- **Purpose:** Identify owner and staff, enforce access, and support invitation and recovery.
- **System of Record:** MySQL.
- **Classification:** Restricted.
- **Retention:** Credential validity and session expiration, plus account and security-record retention, TBD (ARC-OQ-005, ARC-OQ-007).
- **Key Relationships:** Accounts own sessions and link credentials; stable actor identifiers support authorized audit review after staff revocation.

### DATA-002 — Business settings and categories

- **Purpose:** Store one configured currency, reporting settings, and shared category definitions.
- **System of Record:** MySQL.
- **Classification:** Internal.
- **Retention:** TBD (ARC-OQ-007); preserve referenced categories according to approved category policy (ARC-OQ-006).
- **Key Relationships:** Categories are referenced by expenses and category budgets; reporting settings apply to the whole business.

### DATA-003 — Income and expense entries

- **Purpose:** Store the active financial records from which monthly figures are calculated.
- **System of Record:** MySQL.
- **Classification:** Confidential.
- **Retention:** TBD (ARC-OQ-007); user deletion immediately removes the entry from active figures, subject to separate audit retention.
- **Key Relationships:** Entries have a transaction date and type; expense category links support category totals and budgets.

### DATA-004 — Transaction audit events

- **Purpose:** Preserve attributable edit and deletion history with authoritative timestamps and previous and updated values where applicable.
- **System of Record:** MySQL.
- **Classification:** Restricted.
- **Retention:** TBD (ARC-OQ-007), including deleted values, approved audit reviewers, and disposition of backup copies.
- **Key Relationships:** References a stable transaction identifier and the acting account identifier without depending on the edited or deleted row remaining active.

### DATA-005 — Monthly budgets and threshold events

- **Purpose:** Store monthly business-wide and category limits and durable in-app alert events.
- **System of Record:** MySQL.
- **Classification:** Confidential.
- **Retention:** TBD (ARC-OQ-007); deduplication evidence must remain available while the same budget month can still trigger alerts under the approved rules.
- **Key Relationships:** Budget scope identifies the business or an expense category; an alert is unique by month, normalized scope, and threshold.

### Data Migration

- **Required:** No.
- **Approach:** Leave existing historical records in place. Confirm the date cutover and validate a fully captured month for the reporting comparison (assumption from the Product Requirements; ARC-OQ-006, ARC-OQ-012). Schema migrations are deployment changes, not historical data migration.

## 10. Security Architecture

### ARD-SEC-001 — Identity, least privilege, and revocation

- **Related Requirements:** PRD-FR-001, PRD-FR-002, PRD-NFR-001

The implementation must:

- Verify the JWT signature and claims, server-side session state, and account status on every protected request. Enforce the current role on the backend. A request started after revocation commits must fail, even with a previously valid JWT.
- Use secure HttpOnly cookies and CSRF checks for state-changing browser requests. Store passwords with a salted adaptive password hash. Store one-time link verifiers rather than raw credentials; enforce expiry and atomic single use. Commit session invalidation with password reset.

The implementation must not:

- Allow public staff registration, trust client-provided roles, store JWTs in browser local storage, or let staff administer user access.

### ARD-SEC-002 — Financial data, audit, and retention

- **Related Requirements:** PRD-FR-005, PRD-FR-009, PRD-NFR-001, PRD-NFR-005

The implementation must:

- Protect financial data, audit records, sessions, and backups in transit and at rest. Write audit records atomically with transaction edits and deletes. Restrict audit review and protect the history from normal user alteration.
- Confirm applicable legal and contractual retention and deletion rules before launch and test enforcement, including how backup restores handle records already due for deletion. Protect CSV downloads with the same authorization as in-app reports. Neutralize spreadsheet formula interpretation in exported user-controlled text.

The implementation must not:

- Expose audit history without an approved role policy, place financial or credential payloads in operational telemetry, or purge records contrary to approved retention rules or holds.

### ARD-SEC-003 — Release supply-chain controls

- **Related Requirements:** PRD-NFR-001

The implementation must:

- Produce an SBOM for each release candidate and scan resolved dependencies against known vulnerabilities before release.

The implementation must not:

- Release with unresolved High or Critical dependency vulnerabilities or without an SBOM.

### Security Controls

- **Authentication:** Same-origin cookie JWT, live session/account check, one-time invitation and reset links, and adaptive password hashing. Bootstrap, token lifetimes, and abuse limits TBD (ARC-OQ-005).
- **Authorization:** Deny by default; owner-only staff administration; shared finance permissions for both roles; no audit access until an authorized review policy is configured.
- **Secrets Management:** Proposed managed secret storage with environment-specific application identities and least-privilege access. Keep JWT signing material, DB credentials, and email credentials out of code and logs. Rotation procedures TBD (ARC-OQ-013).
- **Encryption:** HTTPS at the public boundary, TLS on database and provider connections, and managed encryption at rest for MySQL and backups. Specific key ownership and configuration are TBD (ARC-OQ-002, ARC-OQ-013).
- **Audit Logging:** Store transaction edit/delete evidence in the application audit store, separate from operational logs. Audit access and retention follow ARC-OQ-007.
- **Dependency/CVE Scanning:** High and Critical unresolved findings block release. Scanner, severity source, and evidence format TBD (ARC-OQ-004).
- **SBOM:** Required for the release candidate; format and evidence location TBD (ARC-OQ-004).

## 11. Reliability, Performance, and Scalability

### ARD-OPS-001 — Workflow latency at launch and growth

- **Target:** Under both agreed workload profiles, p95 transaction save is at most 1 second; p95 dashboard load and monthly report load are each at most 2 seconds; p95 complete CSV download is at most 5 seconds.
- **Validation Method:** Build launch tests from current transaction counts and peak concurrent use and growth tests from expected business growth. Use representative hosted staging, indexed data and a concurrent workflow mix. Time from user action to save confirmation or usable dashboard/report, and from download request initiation to receipt of the entire CSV. Approve exact datasets, concurrency, sample sizes, and client/network conditions before acceptance (ARC-OQ-008).

### ARD-OPS-002 — Managed MySQL recovery

- **Target:** Recovery point objective (RPO) at most 1 hour; recovery time objective (RTO) at most 4 hours.
- **Validation Method:** Use managed backups with point-in-time recovery as the proposed capability. In an isolated drill, seed timestamped commits, simulate database loss, recover, and measure the gap between the failure point and latest recoverable commit. Measure time from service loss to verified application availability. Verify authorized access, transaction and audit consistency, budgets, alerts, and a report before declaring recovery. Provider settings and drill ownership TBD (ARC-OQ-002, ARC-OQ-010).

### ARD-OPS-003 — Concurrent correctness

- **Target:** No lost acknowledged saves, inconsistent totals for the same committed data, duplicate threshold events, or unexpected workflow failures in the agreed growth test.
- **Validation Method:** Run concurrent entry, edit, delete, budget, and reporting workflows. Include edits moving records across periods or categories, conditional-write conflicts, threshold crossings, and forced failure before commit. Reconcile database state, audit, alert uniqueness, dashboard, reports, and CSV against a known transaction set.

### ARD-OPS-004 — Monthly reporting outcome

- **Target:** At least 50% less monthly report preparation time than the measured manual baseline for equivalent scope.
- **Validation Method:** Time one manual reporting month and an equivalent app-based reporting run using agreed start/stop points. Reconcile totals and CSV and have the owner and finance staff validate the run. Baseline, scope, and timing protocol TBD (ARC-OQ-012).

## 12. Observability

- **Logging:** Use the selected cloud's monitoring for structured request and operational logs. Include request ID, route template, outcome, latency, and sanitized error category; preserve request IDs across internal module logs and responses.
- **Metrics:** Track request volume, error rates, latency by workflow, database connection pressure, email submission failures, and backup health. Confirm production dashboards and thresholds in ARC-OQ-010.
- **Tracing:** Correlate by request ID; no distributed tracing deployment at launch.
- **Alerting:** Route actionable platform alerts to the designated operator, covering service availability, abnormal errors or latency, and backup failures. Validate routing with a test alert. Recipient, thresholds, and runbook ownership are TBD (ARC-OQ-001, ARC-OQ-010).
- **Sensitive Data Restrictions:** Do not log passwords, cookies, JWTs, link credentials, financial payloads, CSV contents, or raw URLs that may contain secrets. Restrict log access and apply approved telemetry retention.

## 13. Deployment Architecture

- **Environments:** Local development, separate managed staging, and managed production. Use isolated databases, secrets, and email settings. Use synthetic or approved sanitized data in staging, not unmanaged copies of production financial records.
- **Deployment Model:** One managed FastAPI deployable serves the built React assets and API on the same HTTPS origin. Managed MySQL is reachable over a private connection. No separately deployed notification worker. Service packaging and health endpoints are TBD (ARC-OQ-002, ARC-OQ-004).
- **Configuration Management:** Version non-secret settings separately from secrets. Supply environment settings and managed secrets at runtime. Require approved business currency and reporting parameters before launch data entry.
- **Rollback:** Revert to the prior application artifact without restoring MySQL. Verify schema compatibility in staging; fix schema issues forward. Backups and point-in-time restore are reserved for recovery.
- **Infrastructure as Code:** Define staging and production cloud resources in Terraform after provider selection. State storage, credential ownership, and environment isolation details are TBD (ARC-OQ-002, ARC-OQ-013).

## 14. Testing Architecture

Required test levels:

- **Unit tests:** Validate fixed-point aggregates, reporting boundaries, role rules, threshold comparison and deduplication, and validation errors.
- **Integration tests:** Use MySQL to verify constraints, concurrent edits, consistent reads, atomic mutation/audit/alert writes, single-use links, session invalidation, and backward-compatible migrations.
- **Contract tests:** Verify API input/output and error shapes, CSV parity and spreadsheet safety, and provider response handling with a provider sandbox or test double.
- **End-to-end tests:** Exercise invitation and sign-in, shared financial CRUD, budget alerts for both roles, and monthly report review/export. Include keyboard operation, usable error feedback, and non-chart access to figures; formal browser/device and accessibility criteria are TBD (ARC-OQ-011).
- **Security tests:** Verify rejection of missing, expired, or revoked sessions; deny staff access to owner actions; enforce CSRF protection; verify single-use links and session invalidation on reset; check access and retention rules for audit and export.
- **Performance tests:** Run both approved workload profiles and capture end-to-end p95 latency and concurrent correctness. Rehearse rollback and database recovery in isolated environments.

Minimum quality expectations:

- **Coverage Threshold:** At least 80% line coverage for backend business logic, measured with a coverage report scoped to the application domain and use-case modules. Exact module list TBD (ARC-OQ-004).
- **Blocking Security Severity:** No unresolved High or Critical dependency vulnerabilities. A release SBOM is required.
- **Required Build/Lint Checks:** Successful frontend build, passing frontend and backend lint, and passing required tests. Tooling and evidence format TBD (ARC-OQ-004).

## 15. Architecture Constraints

- ARC-CON-001 — Use React, HTML, CSS, and Bootstrap for the frontend, Python FastAPI for the backend, MySQL for persistence, and JWT for authentication.
- ARC-CON-002 — Serve one business and use one configured currency. Enter new transactions manually; no historical import, bank feed, or multi-currency processing at launch.
- ARC-CON-003 — Use one managed cloud provider for the application and MySQL and one modular backend deployable without a separate worker. Provider selection remains open.
- ARC-CON-004 — Budget notifications are in-app only. Managed email is used for staff invitations and password recovery. PDF export and all smart features are out of launch scope.
- ARC-CON-005 — Confirm and enforce applicable legal and contractual retention and deletion rules for financial records and transaction audit history before launch. Do not assume a jurisdiction, retention period, or audit access policy.
- ARC-CON-006 — Launch requires all Must requirements to pass and a monthly reporting run validated by the owner and finance staff. No fixed launch date or spending cap has been selected.
- ARC-CON-007 — Require the stated build, lint, test, coverage, dependency scanning, and SBOM checks for release. Keep the prior application compatible with a migrated schema for rollback.

## 16. Risks and Trade-offs

| ID | Risk/Trade-off | Impact | Mitigation |
|---|---|---|---|
| ARC-RISK-001 | Synchronous budget checks and shared month locks increase write contention. | Concurrent entry could exceed p95 targets. | Keep transactions short, index monthly queries, lock affected scopes in deterministic order, and load-test competing writes. |
| ARC-RISK-002 | Email provider outage or delayed delivery affects onboarding and recovery. | Staff invitations or password resets may be delayed. | Keep email off finance paths, distinguish send acceptance from actual delivery, and agree on safe resend and support procedures. |
| ARC-RISK-003 | Late retention or hosting decisions change storage and recovery choices. | Audit workflows, region selection, or backup policy may need rework. | Resolve applicable rules and provider capabilities before production setup; test retained data, deletion, and restore behavior. |
| ARC-RISK-004 | JWT authorization depends on MySQL. | A database outage interrupts protected access. | Fail closed; monitor DB health and verify recovery rather than accepting stale authorization. |
| ARC-RISK-005 | Manual omissions or a partial cutover month distort financial reporting. | Budget alerts or the reported time savings may be misleading. | Validate entries, reconcile the trial report, and compare equivalent, fully captured reporting work. |
| ARC-RISK-006 | Backward-compatible schema changes can extend migration work. | Cleanup may need a later release. | Test mixed-version compatibility in staging and track when old schema can be retired safely. |

## 17. Open Architecture Questions

| ID | Question | Owner | Status | Decision/Due Date |
|---|---|---|---|---|
| ARC-OQ-001 | Who owns the ARD, contributes to it, approves it, and receives operational alerts? Record names, document update date, and approval dates when known. | Business owner and engineering lead | Open | TBD; before approval or operational handoff, as applicable |
| ARC-OQ-002 | Which cloud account, provider, region, service tiers, networking, recovery capabilities, and operating budget will be used? | Business owner and designated operator | Open | TBD; before cloud provisioning |
| ARC-OQ-003 | Which email provider, verified sender, interface/version, delivery diagnostics, and retry/idempotency rules apply? HTTPS API is an assumption. | Business owner and engineering lead | Open | TBD; before onboarding/recovery integration acceptance |
| ARC-OQ-004 | Which supported versions, repository areas, API contracts and tooling, migration tooling, security evidence formats, coverage module list, and packaging standards apply? Is create-request idempotency needed? | Engineering lead | Open | TBD; before implementation baselines and release verification |
| ARC-OQ-005 | How is the first owner provisioned? What are the session and link lifetimes, expiration and resend behavior, and authentication abuse controls? | Engineering lead and security reviewer | Open | TBD; before account workflow acceptance |
| ARC-OQ-006 | What currency and precision, reporting period and time zone, cutover date, transaction fields, refund/reversal rules, and category retirement behavior apply? Calendar months by transaction date are the working assumption. | Business owner and finance staff | Open | TBD; before transaction acceptance and launch record entry |
| ARC-OQ-007 | What legal or contractual retention, deletion, and hold rules apply to financial, audit, identity, telemetry, and backup data? Confirm proposed classifications and who may review audit history. | Business owner and security reviewer | Open | TBD; before audit acceptance and launch |
| ARC-OQ-008 | What measured record volumes, peak concurrency, expected growth, workload mix, sampling, and client/network conditions define each performance test? | Product owner and engineering lead | Open | TBD; before performance acceptance |
| ARC-OQ-009 | How do new or removed budgets behave when current spending already exceeds a threshold, and is per-user notification read state needed? | Business owner and finance staff | Open | TBD; before notification acceptance |
| ARC-OQ-010 | What backup settings, recovery drill schedule, monitoring thresholds, incident runbooks, and rollout/support arrangements apply? | Designated operator and business owner | Open | TBD; before launch readiness review |
| ARC-OQ-011 | What browsers, devices, and formal accessibility criteria must the core workflows meet? | Product owner | Open | TBD; before usability and accessibility acceptance |
| ARC-OQ-012 | What CSV columns and detail are required, and what measured manual baseline and timing boundaries define equivalent reporting work? A fully captured month is the working assumption. | Business owner and finance staff | Open | TBD; before export acceptance and the timed comparison |
| ARC-OQ-013 | Who owns encryption keys, secret rotation, production access, and Terraform state, and what separation and recovery procedures apply? | Designated operator and security reviewer | Open | TBD; before managed environments are provisioned |

## 18. Feature Mapping

| Feature | Relevant Components | Decision IDs | Interface IDs | Security IDs |
|---|---|---|---|---|
| FEAT-001 | COMP-001, COMP-002, COMP-006, COMP-007 | ARD-DEC-001, ARD-DEC-002, ARD-DEC-005 | ARD-API-001, ARD-API-005 | ARD-SEC-001, ARD-SEC-002, ARD-SEC-003 |
| FEAT-002 | COMP-001, COMP-002, COMP-003, COMP-004, COMP-006 | ARD-DEC-001, ARD-DEC-003, ARD-DEC-004, ARD-DEC-005 | ARD-API-002 | ARD-SEC-001, ARD-SEC-002, ARD-SEC-003 |
| FEAT-003 | COMP-001, COMP-002, COMP-004, COMP-005, COMP-006 | ARD-DEC-001, ARD-DEC-004, ARD-DEC-005 | ARD-API-004 | ARD-SEC-001, ARD-SEC-002, ARD-SEC-003 |
| FEAT-004 | COMP-001, COMP-002, COMP-003, COMP-004, COMP-006 | ARD-DEC-001, ARD-DEC-003, ARD-DEC-004, ARD-DEC-005 | ARD-API-002, ARD-API-003 | ARD-SEC-001, ARD-SEC-002, ARD-SEC-003 |

## 19. Approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Solution Architect | TBD (ARC-OQ-001) | Pending | TBD (ARC-OQ-001) |
| Security Reviewer | TBD (ARC-OQ-001) | Pending | TBD (ARC-OQ-001) |
| Engineering Lead | TBD (ARC-OQ-001) | Pending | TBD (ARC-OQ-001) |