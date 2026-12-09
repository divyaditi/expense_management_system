# Monthly reporting acceptance (FEAT-003 / TASK-004)

This record supports AC-004. It separates checks provided by the repository,
measurements captured on hosted staging, and decisions that still require
approval. The [PRD](prd.md) defines product scope and the [ARD](ard.md) defines
the performance and correctness targets. Synthetic fixtures do not establish
launch volumes, a manual baseline, or an approved export contract.

## Evidence status

| Area | Evidence or next artifact | Status |
| --- | --- | --- |
| Local build and runtime smoke | Vite build succeeded. Uvicorn served `/api/health`, `/dashboard`, and `/reports` with HTTP 200; unauthenticated requests to all three reporting APIs returned HTTP 401. | Observed locally; not hosted, authenticated, or a latency measurement |
| Automated reconciliation | `backend/tests/test_monthly_reports.py`: exact decimal totals, days 7/8 and leap day, neighboring months, category assignment, soft deletion, both roles and current-session enforcement, parsed CSV parity | Checks provided; results belong to validation |
| InnoDB reconciliation | Real MySQL runs of the HTTP cases and a pinned read across competing edits; fresh outputs and budget usage agree with the winning commit, one stale write is rejected, and both roles see one threshold event | Awaiting a configured validation run |
| Browser and accessibility | Completed browser checklist with build, environment, expected/actual results and evidence references | Not measured; matrix and formal criteria pending OQ-005 / ARC-OQ-011 |
| Workflow latency and growth correctness | Approved staging profiles, raw observations, p95 per workflow and reconciliation report | Not measured; workloads pending OQ-004 / ARC-OQ-008 |
| Monthly report and KPI-001 | Agreed timing protocol, manual and app elapsed times, source reconciliation, and role signoffs | Not measured; baseline, period, cutover and CSV detail pending OQ-001/002/010 and ARC-OQ-006/012 |

The HTTP cases use the existing SQLite contract fixture and, when configured,
an isolated migrated MySQL schema. SQLite does not validate InnoDB behavior.
For MySQL setup see [Backend verification](../backend/README.md); a skipped
MySQL case is not a pass. Retain the validation run ID, commit, MySQL version,
and actual pass/fail/skip results. Use only synthetic fixtures for automated
and load checks; keep business reconciliation evidence in restricted storage.

## Browser acceptance checklist

On hosted staging, record the build, browser/OS/device, viewport, input method,
assistive technology when used, role, selected month, and evidence reference.
Run these scenarios as owner and finance staff on the approved matrix:

1. Sign in and confirm Dashboard is the landing page. On Dashboard and
   Reports, find the month control by its accessible name and select the same
   populated month using the keyboard. Tab through the navigation, transaction
   link, month picker and export control in a logical order. Check visible
   focus, no traps, and sensible focus after navigation, dialog dismissal and
   failed retries. Check loading and recovery announcements with assistive
   technology.
2. Read weekly spans and amounts and category names and amounts without
   relying on chart colors or graphics. Read report headings, totals, and
   budget labels and status. Compare both views and the completed CSV to an
   independently tallied source set for the same committed month and currency.
3. Switch to an empty month. Verify zero totals, helpful empty messaging, no
   stale figures from the previous month, and a valid zero-total CSV. In an
   isolated staging run, induce a report load error and a download error.
   Verify useful error text, keyboard retry, recovery to the selected month,
   and no false success or corrupt download. After revoking staff, verify the
   protected outputs are no longer accessible on the next request.

Log expected and actual results, status (pass, fail or not run), defects, and
where evidence is stored. A smoke response or an automated API check is not
formal accessibility acceptance.

## Hosted staging profiles

Obtain Product Owner and engineering lead approval by profile before running
the acceptance workload. Use the same HTTPS origin, representative app and
private managed MySQL configuration, indexed and migrated data, and real
browser interactions. Record the approval names/date and the staging build,
region, service tiers, database version, migrations and index configuration.

| Profile input to approve | Launch | Growth |
| --- | --- | --- |
| Dataset: active/deleted transactions, months and date density, categories, budgets, accounts and representative export size | Pending: observed launch volumes and distribution | Pending: growth horizon, forecast volumes and distribution |
| Concurrent users, roles, peak arrival rate and pacing | Pending: expected launch peak | Pending: forecast peak and contention mix |
| Workflow mix, including write/read ratios and period/category moves | Pending: representative launch mix | Pending: forecast mix, including conflicting writes and threshold crossings |
| Samples per timed workflow, run length, repeats, warm-up and cache conditions | Pending approval | Pending approval |
| Browser/device, network latency/bandwidth/loss, region and connection conditions | Pending approval | Pending approval |

Time in the browser using a monotonic clock. Include network and rendering;
do not substitute API server timings. Run the approved workflow mix
concurrently for each profile. For each successful workflow, retain elapsed
times and compute the nearest-rank p95 (sort durations and take the sample at
one-based rank `ceil(0.95 × n)`). Report attempted/successful counts, timeouts,
expected conflicts, and unexpected failures separately; do not hide failures
by excluding them from the overall acceptance decision. Retain raw samples and
report the measured p95 against each ARD-OPS-001 target:

| Workflow | Start → stop | ARD p95 target | Launch p95 / n | Growth p95 / n |
| --- | --- | --- | --- | --- |
| Transaction save | Submit action → visible save acknowledgement | ≤ 1 s | Not measured | Not measured |
| Dashboard load | Navigation or month selection → selected month's figures and budget usage usable | ≤ 2 s | Not measured | Not measured |
| Monthly report load | Navigation or month selection → selected month's totals and breakdown usable | ≤ 2 s | Not measured | Not measured |
| CSV download | Initiate export → browser has received the whole file (verify file completion and parse it) | ≤ 5 s | Not measured | Not measured |

For ARD-OPS-003 under growth, overlap entry, edit, deletion, budget changes
and reporting. Exercise moves across months and categories, competing edits
using the same version, repeated threshold crossings and an isolated forced
failure before commit. Record acknowledged writes, expected `409` conflicts
and unexpected outcomes separately. Verify that rejected edits and rolled-back
writes leave no partial transaction, audit, budget or alert change, and that
acknowledged changes and their expected audit and alert effects persist.
Compare event keys by month, scope and threshold, and confirm the two roles see
the same events with no duplicates. At a known committed checkpoint (pause
writes for the three requests, or record an equivalent pinned state), tally
active source entries independently in exact decimals by month, week and
category. Reconcile that tally with dashboard buckets and budget usage, report
figures and the fully parsed CSV. Consecutive HTTP requests during changing
data may observe different commits; do not treat those as same-state evidence.
Keep the source manifest, operation outcomes, discrepancies and evidence IDs.

## Manual baseline and app comparison

Before timing, the business owner and finance staff approve the currency and
precision, period/calendar and time zone, cutover, CSV fields and detail, and
equivalent scope and timing boundaries. Specify the report deliverables,
included preparation and review work, treatment of breaks or corrections, and
the same start/stop events for both runs. A proposed boundary is the first
preparation action after the month's source records are ready through completion
of the agreed report outputs and reconciliation. Agree explicitly whether
routine record entry is outside preparation time; do not time one run with
missing source records or silently change the scope to improve the result.

1. Time one month using the actual manual process; capture the period,
   comparable source volume, start/stop times, deviations and elapsed time.
2. Time the equivalent app report for a fully captured month after the agreed
   cutover. Capture the same metadata and verify no missing records. Compare
   the in-app figures and whole CSV to an independent tally of the same source
   records by period and category. Log and resolve differences before signoff.
3. For a positive, measured baseline, calculate
   `100 × (manual elapsed − app elapsed) / manual elapsed` using the same time
   units. Compare with the ≥ 50% KPI-001 and ARD-OPS-004 target. Obtain explicit
   signoff from the business owner and finance staff on the report, export,
   reconciliation and timed comparison. Store dates and evidence references.

| Evidence to record | Result |
| --- | --- |
| Approved equivalent scope and timing protocol | Pending |
| Manual period, source volume, start/stop and elapsed time | Not measured |
| App period, source volume, start/stop and elapsed time | Not measured |
| In-app/CSV reconciliation and discrepancy resolution | Pending |
| Reduction and result against the ≥ 50% target | Not calculated |
| Business owner signoff (name, decision, date, evidence) | Pending |
| Finance staff signoff (name, decision, date, evidence) | Pending |
