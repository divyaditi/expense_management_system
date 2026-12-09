# Product Requirements Document (PRD)

## Document Metadata

- **Product/Application:** Expense Management System
- **Document ID:** PRD-EXPENSE-TRACKER
- **Version:** Draft v1
- **Status:** Draft
- **Owner:** TBD
- **Contributors:** TBD
- **Last Updated:** TBD

---

## 1. Executive Summary

Build a web application for a small business to record income and expenses, manage monthly budgets, monitor spending, and prepare financial reports. The owner and finance staff share one set of business records. They can review reports in the app, export CSV files for spreadsheet work, and receive in-app alerts when spending reaches budget thresholds.

The first release focuses on reducing monthly report preparation time by at least 50%. It uses manual transaction entry and leaves historical records where they are. AI categorization, spending prediction, receipt scanning, and savings recommendations are deferred.

## 2. Problem Statement

Manual tracking takes too much time for the owner and finance staff, especially when preparing monthly reports. The team will time one month using the current process to establish the baseline; no measured baseline is available yet.

## 3. Product Vision

Give the owner and finance staff one shared place to record financial activity, see how spending compares with monthly budgets, and prepare a report from the same records they use day to day.

## 4. Goals and Success Measures

### 4.1 Goals

- Cut monthly report preparation time by at least half.
- Make income, spending, and budget usage visible to the owner and finance staff.
- Preserve accountability for changes to shared financial records.

### 4.2 Success Measures

| ID | Measure | Baseline | Target | Measurement Method |
|---|---|---:|---:|---|
| KPI-001 | Monthly report preparation time | TBD; time one month using the current manual process (OQ-001) | At least 50% less time | Compare elapsed preparation time for the current process and the app-based reporting run. Use equivalent report scope and the same agreed start and stop points. |

## 5. Scope

### 5.1 In Scope

- Owner-managed staff invitations and access; sign-in using JWT authentication.
- One business, with shared records and one configured business currency.
- Manual income and expense entry, editing, deletion, category management, and a transaction audit history.
- Dashboard with income, spending, and spending charts; monthly limits for the whole business and individual expense categories.
- Monthly in-app reports, CSV export, and in-app budget alerts at 80% and 100%.

### 5.2 Out of Scope

- Employee expense submission or approval workflows, public staff registration, and separate workspaces for multiple businesses.
- Historical migration, CSV imports, bank feeds, and multi-currency conversion or reporting.
- PDF report export and email budget alerts. The in-app-only decision applies to budget alerts, not staff invitations.
- AI-based expense categorization, spending prediction, receipt scanning (OCR), and savings recommendations for the first release.

## 6. Personas and Users

### PERSONA-001 — Business Owner

- **Description:** Manages staff access and shares responsibility for transactions, categories, budgets, and reports.
- **Primary Need:** See business income, spending, and budget usage without compiling the figures manually.
- **Key Pain Point:** Monthly report preparation takes too much time.

### PERSONA-002 — Finance Staff

- **Description:** Uses an owner-invited account to manage the shared financial records, budgets, and reports.
- **Primary Need:** Maintain transactions and generate monthly reports from the same records.
- **Key Pain Point:** Manual tracking and report preparation consume time each month.

## 7. Assumptions and Dependencies

### Assumptions

- ASM-001 — Calendar months based on transaction date are the working basis for reports and budgets (assumption). Confirm the period and cutover rules in OQ-002.
- ASM-002 — The app-based timing comparison will use a reporting month fully captured in the app so the lack of historical migration does not skew the comparison (assumption).

### Dependencies

- DEP-001 — The owner and finance staff time the current manual process and participate in the app-based reporting validation.
- DEP-002 — The business confirms applicable legal and contractual retention and deletion rules before launch.
- DEP-003 — The business confirms the configured currency and reporting period rules before entering launch records.

## 8. Functional Requirements

### PRD-FR-001 — Invitations and Sign-In

- **Priority:** Must
- **Feature:** FEAT-001
- **Persona:** PERSONA-001, PERSONA-002

**Requirement**

The system shall let the owner invite finance staff, let invited staff set their own passwords, and authenticate the owner and staff using JWTs.

**Business Rationale**

Staff can join without the owner creating or handling their passwords.

**Acceptance Criteria**

1. A staff member who receives and accepts an owner invitation can set a password and sign in to the shared business records.
2. Invalid credentials do not grant access, and an uninvited person cannot register as finance staff or view business records.

---

### PRD-FR-002 — Manage Staff Access

- **Priority:** Must
- **Feature:** FEAT-001
- **Persona:** PERSONA-001, PERSONA-002

**Requirement**

The system shall restrict staff access management to the owner and let both roles manage the same transactions, categories, budgets, and reports.

**Acceptance Criteria**

1. An owner can grant access through an invitation and revoke staff access; a staff member cannot perform either action.
2. When the owner revokes access, the former staff account can no longer retrieve or change business records, including through a previously authenticated session.
3. A transaction saved by either role is visible to the other role in the shared records.

### PRD-FR-003 — Manage Income and Expenses

- **Priority:** Must
- **Feature:** FEAT-002
- **Persona:** PERSONA-001, PERSONA-002

**Requirement**

The system shall let both roles manually add, edit, and delete income and expense entries in the configured business currency.

**Acceptance Criteria**

1. A saved expense increases the relevant spending total, while a saved income entry increases the relevant income total without increasing spending.
2. Editing an entry updates the affected totals, including both months if the transaction moves to a different month. Deleting an entry removes its contribution to active totals.
3. An entry with missing required information or an invalid amount is not saved; the app indicates what the user needs to correct. The final field and validation rules are tracked in OQ-003.

### PRD-FR-004 — Manage Categories

- **Priority:** Must
- **Feature:** FEAT-002
- **Persona:** PERSONA-001, PERSONA-002

**Requirement**

The system shall let both roles create and maintain categories and assign expense entries to them.

**Acceptance Criteria**

1. A category created by either role becomes available to both roles when entering an expense.
2. Reassigning an expense moves its amount from the old category to the new one in the applicable spending breakdown and category budget calculations without changing total spending.

### PRD-FR-005 — Retain Transaction Audit History

- **Priority:** Must
- **Feature:** FEAT-002
- **Persona:** PERSONA-001, PERSONA-002

**Requirement**

The system shall keep a transaction audit history showing who edited or deleted an income or expense entry, when they did so, and what changed. It shall retain deleted entries in that history subject to the confirmed retention and deletion rules.

**Acceptance Criteria**

1. After a staff member changes an expense amount, the audit history identifies the actor and time and shows the previous and updated amounts.
2. After a user deletes an income entry, the entry is absent from active records and reports, but an authorized audit review can still identify the deleted values, actor, and time within the applicable retention period.

### PRD-FR-006 — Show Financial Dashboard

- **Priority:** Must
- **Feature:** FEAT-003
- **Persona:** PERSONA-001, PERSONA-002

**Requirement**

The system shall show monthly income, spending, spending charts, and budget usage to both roles.

**Acceptance Criteria**

1. For a month with recorded income and expenses, the dashboard totals and chart values match active entries and the corresponding monthly report.
2. A month with no transactions shows zero totals and a clear empty state rather than carrying over figures from another month.

### PRD-FR-007 — Manage Monthly Budgets

- **Priority:** Must
- **Feature:** FEAT-004
- **Persona:** PERSONA-001, PERSONA-002

**Requirement**

The system shall let both roles set monthly spending limits for the whole business and for individual expense categories in the configured business currency.

**Acceptance Criteria**

1. Users can set a business-wide limit and a category limit for the same month and see usage against each independently.
2. A recorded expense contributes to business-wide usage and to usage for its assigned category when that category has a budget. Income and expenses outside the budget month do not count toward that limit.
3. Changing an expense amount, month, or category updates the affected budget usage; deleting the expense removes its contribution.

### PRD-FR-008 — Send In-App Budget Alerts

- **Priority:** Must
- **Feature:** FEAT-004
- **Persona:** PERSONA-001, PERSONA-002

**Requirement**

The system shall notify the owner and finance staff in the app when spending reaches or exceeds 80% and 100% of a monthly business-wide or category limit.

**Acceptance Criteria**

1. When spending first reaches 80% without reaching 100%, both roles see an in-app warning identifying the budget and month. When spending then reaches or exceeds 100%, both roles see a separate limit alert.
2. The threshold tests pass independently for business-wide and category budgets. Neither threshold sends an email.

### PRD-FR-009 — Generate and Export Monthly Reports

- **Priority:** Must
- **Feature:** FEAT-003
- **Persona:** PERSONA-001, PERSONA-002

**Requirement**

The system shall let both roles review monthly income and expense totals and spending by category in the app and export the selected month's report as CSV for spreadsheet use.

**Acceptance Criteria**

1. For a known set of transactions across multiple months, the selected month's report shows the correct income total, expense total, and category spending breakdown in the configured currency. It excludes deleted entries and entries dated outside that month.
2. The downloaded CSV opens in a spreadsheet, identifies the selected reporting period, and agrees with the corresponding report figures shown in the app.

## 9. Non-Functional Requirements

### PRD-NFR-001 — Access Control and Credential Protection

- **Category:** Security
- **Priority:** Must

**Requirement**

The system shall enforce authentication and role permissions on the backend for business records, report exports, and owner-only access management. Stored passwords shall not be readable as plaintext.

**Acceptance Criteria**

1. Protected requests without a valid JWT disclose no business data and make no changes. A valid staff JWT does not authorize owner-only actions.
2. Inspection of stored account records confirms that passwords are not stored in plaintext.

### PRD-NFR-002 — Interactive and Reporting Performance

- **Category:** Performance
- **Priority:** Must

**Requirement**

The system shall meet the agreed response-time limits for transaction saves, dashboard loads, monthly reports, and CSV exports under the agreed launch workload. Limits and test conditions are TBD (OQ-004).

**Acceptance Criteria**

1. Timed runs with the agreed record volume and concurrent usage meet the approved limits for each named workflow.

### PRD-NFR-003 — Growth Within One Business

- **Category:** Scalability
- **Priority:** Must

**Requirement**

The system shall support the expected growth in records and concurrent staff usage for one business. The growth workload is TBD (OQ-004).

**Acceptance Criteria**

1. At the agreed growth workload, concurrent users can complete entry and reporting workflows without lost saves, inconsistent totals, or failures, and the agreed growth performance limits are met.

### PRD-NFR-004 — Usability and Accessibility

- **Category:** Accessibility
- **Priority:** Must

**Requirement**

The system shall provide a user-friendly interface for transaction entry, budget review, and report export. Formal accessibility criteria are TBD (OQ-005).

**Acceptance Criteria**

1. The owner and finance staff complete their applicable core workflows during acceptance testing and can identify and correct an invalid transaction entry from the feedback shown in the app.
2. The core workflows pass the accessibility checks agreed before launch.

### PRD-NFR-005 — Retention and Deletion Compliance

- **Category:** Compliance
- **Priority:** Must

**Requirement**

The system shall apply the legal and contractual retention and deletion rules confirmed before launch for financial records and transaction audit history. The specific rules are TBD (OQ-006).

**Acceptance Criteria**

1. Before launch, the applicable requirements and approved handling rules are documented. Verification shows that financial records and audit history are retained or deleted as required under those rules.

## 10. User Journeys

### JOURNEY-001 — Onboard Finance Staff

1. The owner sends a staff invitation.
2. The staff member accepts the invitation, sets a password, and signs in.
3. The staff member can work with the shared records but cannot manage user access.

**Related Requirements:** PRD-FR-001, PRD-FR-002, PRD-NFR-001

### JOURNEY-002 — Track Spending Against a Budget

1. The owner or finance staff sets monthly business-wide and category limits.
2. Finance staff records a categorized expense and reviews budget usage on the dashboard.
3. The owner and finance staff see the applicable in-app alerts as spending reaches the warning and limit thresholds.

**Related Requirements:** PRD-FR-003, PRD-FR-004, PRD-FR-006, PRD-FR-007, PRD-FR-008

### JOURNEY-003 — Prepare the Monthly Report

1. Finance staff selects the reporting month and checks the income totals and spending breakdown.
2. If a transaction needs correction, staff corrects it and regenerates the report; the change remains in the audit history.
3. Staff exports the CSV for spreadsheet work, and the owner reviews the same figures in the app.

**Related Requirements:** PRD-FR-003, PRD-FR-005, PRD-FR-009, PRD-NFR-002, PRD-NFR-004

## 11. Feature Breakdown

### FEAT-001 — Account and Admin Management

- **Summary:** Owner-controlled invitations and staff access, with JWT sign-in for both roles.
- **Priority:** Must
- **Related Requirements:** PRD-FR-001, PRD-FR-002, PRD-NFR-001
- **Expected Spec File:** `specs/FEAT-001-account-and-admin-management.spec.md`

### FEAT-002 — Transactions, Categories, and Audit History

- **Summary:** Manual income and expense management, shared categories, and a history of transaction edits and deletions.
- **Priority:** Must
- **Related Requirements:** PRD-FR-003, PRD-FR-004, PRD-FR-005, PRD-NFR-005
- **Expected Spec File:** `specs/FEAT-002-transactions-categories-and-audit-history.spec.md`

### FEAT-003 — Dashboard and Monthly Reporting

- **Summary:** Monthly totals, spending charts, in-app reports, and CSV export.
- **Priority:** Must
- **Related Requirements:** PRD-FR-006, PRD-FR-009, PRD-NFR-002, PRD-NFR-003, PRD-NFR-004
- **Expected Spec File:** `specs/FEAT-003-dashboard-and-monthly-reporting.spec.md`

### FEAT-004 — Budgets and Alerts

- **Summary:** Monthly business-wide and category limits with in-app threshold notifications.
- **Priority:** Must
- **Related Requirements:** PRD-FR-007, PRD-FR-008
- **Expected Spec File:** `specs/FEAT-004-budgets-and-alerts.spec.md`

## 12. Constraints

- CON-001 — Frontend: React.js, HTML, CSS, and Bootstrap. Backend: Python. Database: MySQL. Authentication: JWT.
- CON-002 — The first release serves one small business and uses one configured currency for transactions, budgets, and reports.
- CON-003 — New transactions are entered manually. Historical records remain in their existing location.
- CON-004 — Launch requires confirmation of applicable legal and contractual retention and deletion rules, acceptance of all Must requirements, and a monthly reporting run validated by the owner and finance staff. No fixed launch date was selected; project spending constraints remain open (OQ-009).

## 13. Risks

| ID | Risk | Impact | Likelihood | Mitigation |
|---|---|---|---|---|
| RISK-001 | Incomplete or miscategoriz​ed manual entries make reports or budget alerts unreliable. | Incorrect figures can undermine confidence in the monthly report. | Not assessed | Verify entry validation and reconcile the trial report against the records used to prepare it. |
| RISK-002 | The first app report covers only part of a month because historical transactions are not imported. | The report may understate activity and distort the timing comparison. | Not assessed | Confirm the cutover and use a fully captured month for the comparison. |
| RISK-003 | Retention or deletion obligations are confirmed late. | Audit handling may need to change before launch. | Not assessed | Resolve the applicable rules before approving or releasing the audit workflow. |

## 14. Open Questions

| ID | Question | Owner | Status | Decision/Due Date |
|---|---|---|---|---|
| OQ-001 | What is the measured manual preparation time, and what report scope and timing boundaries will make the comparison equivalent? | Business owner and finance staff | Open | Before the app-based timing comparison |
| OQ-002 | What business currency, reporting calendar, time zone, and transaction entry cutover apply? | Business owner and finance staff | Open | Before launch records are entered |
| OQ-003 | Which transaction fields are required, how should refunds or reversals be entered, and what happens when a user retires a category already used by transactions or budgets? | Business owner and finance staff | Open | Before transaction and category acceptance |
| OQ-004 | What launch and growth record volumes, concurrent usage, and response-time thresholds should be tested? | Product Owner | Open | Before performance and scalability acceptance |
| OQ-005 | What browser, device, and accessibility criteria must the core workflows meet? | Product Owner | Open | Before usability and accessibility acceptance |
| OQ-006 | What legal or contractual retention and deletion rules apply, and which roles may review transaction audit history? | Business owner | Open | Before launch |
| OQ-007 | How is the first owner account provisioned, and how should account recovery and expired invitations work? | Product Owner | Open | Before account workflow acceptance |
| OQ-008 | Should one change that crosses both thresholds show both alerts, and when should alerts repeat if spending falls and rises again or a limit changes? | Business owner and finance staff | Open | Before notification acceptance |
| OQ-009 | Is there a development or operating spend cap, and what rollout, training, and support arrangements are needed? | Business owner | Open | Before launch planning is finalized |
| OQ-010 | What exact columns and row detail are needed in the CSV beyond the report figures shown in the app? | Business owner and finance staff | Open | Before report export acceptance |

## 15. Release and Rollout Considerations

- **Target Release:** First release. Launch once the owner and finance staff validate a monthly reporting run and all Must-priority requirements pass.
- **Rollout Approach:** Validate with the owner and finance staff before launch. Any staging beyond that validation is TBD (OQ-009).
- **Migration Considerations:** Leave historical records where they are. Agree on the cutover for new manual entries before the first reporting run (OQ-002).
- **Training/Support Considerations:** Training needs and support ownership are TBD (OQ-009).

## 16. Definition of Product Success

The product is successful when:

- Preparing the monthly report takes at least 50% less time than the measured manual baseline for equivalent work.
- The owner and finance staff validate a monthly reporting run, including the in-app figures and CSV export.
- All Must-priority requirements are accepted.
- Required quality, security, and compliance outcomes are evidenced.

## 17. Approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Product Owner | TBD | Pending | TBD |
| Business Sponsor | TBD | Pending | TBD |