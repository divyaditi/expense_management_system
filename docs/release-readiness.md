# Release verification and recovery

This is an unchecked release checklist, not a sign-off. Record the candidate
commit and artifact digest, environment, UTC timestamp, responsible reviewer,
result, and evidence location for each gate. Pending means no release credit;
local scaffold checks do not demonstrate managed-environment readiness. Use the
[PRD](prd.md) for scope and the [ARD](ard.md) for architecture and open decisions.

## Build and verification

- [ ] Run each command from its indicated application directory in a clean
  checkout using the release toolchain. Stop on any failed build, lint, or
  required test. Keep reports in the release evidence store, not in Git.

| Directory | Commands |
| --- | --- |
| `frontend/` | `npm ci`, `npm run build`, `npx eslint .`, `npx jest --coverage --coverageReporters=text --coverageReporters=json-summary` |
| `backend/` | `python -m pip install -r requirements.txt`, `ruff check .`, `python -m pytest --cov=api --cov-report=term-missing` |

Provision Ruff in the release toolchain. The backend command above reports
scaffold coverage; it does not satisfy the business-logic gate.

- [ ] Build the frontend first. For a local same-origin smoke check, start
  `python -m uvicorn api.main:app` from `backend/`. For staging, repeat against
  the candidate on its HTTPS origin. Check `GET /api/health` returns HTTP 200
  and JSON `{"status":"ok"}`; `GET /` and a client deep link with
  `Accept: text/html` return the SPA; a referenced built asset loads; a missing
  asset and an unmatched `/api/v1/` path return 404 rather than the SPA. Check
  that the unmatched API response is JSON even with `Accept: text/html`.
  Liveness is not MySQL readiness; exercise a database-backed workflow in
  staging when one exists. Stop the local process after the check.
- [ ] Once domain modules exist, require **at least 80% backend business-logic
  line coverage**. Under ARC-OQ-004, review and record all domain and use-case
  Python files (including new ones) so unimported files count. In a Bash shell
  in `backend/`, pass the approved file paths as arguments to the function
  below and set `BUSINESS_COVERAGE_JSON` to an absolute output path in the
  release evidence store. Measure from the files' parent directories, but
  apply the gate only to the approved files. Exclude tests, migrations, and
  scaffold wiring from that list. Until the approved files exist, mark this
  gate pending, not passed.

  ```bash
  check_business_coverage() {
      if [ "$#" -eq 0 ]; then
          printf '%s\n' 'An approved business-logic file list is required.' >&2
          return 2
      fi
      if [[ ${BUSINESS_COVERAGE_JSON:-} != /* ]]; then
          printf '%s\n' 'Set BUSINESS_COVERAGE_JSON to an absolute path.' >&2
          return 2
      fi
      local file absolute_file
      local -a sources=() files=()
      for file in "$@"; do
          if [[ $file != *.py || ! -f $file ]]; then
              printf 'Missing or invalid approved Python file: %s\n' "$file" >&2
              return 2
          fi
          absolute_file=$(realpath -- "$file") || return
          files+=("$absolute_file")
          sources+=("--cov=$(dirname -- "$absolute_file")")
      done
      local IFS=,
      python -m pytest "${sources[@]}" --cov-report= || return
      python -m coverage json --include="${files[*]}" \
          -o "$BUSINESS_COVERAGE_JSON" || return
      python - "$BUSINESS_COVERAGE_JSON" "${files[@]}" <<'PY'
  import json
  import sys
  from pathlib import Path

  report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
  approved = {Path(path).resolve() for path in sys.argv[2:]}
  reported = {Path(path).resolve() for path in report["files"]}
  if approved != reported:
      for path in sorted(approved - reported):
          print(f"Approved file missing from coverage: {path}", file=sys.stderr)
      for path in sorted(reported - approved):
          print(f"Unexpected file in coverage: {path}", file=sys.stderr)
      sys.exit(1)

  covered = report["totals"]["covered_lines"]
  statements = report["totals"]["num_statements"]
  print(f"Covered {covered} of {statements} approved lines (minimum 80%).")
  if not statements or covered * 100 < statements * 80:
      sys.exit(1)
  PY
  }
  ```

- [ ] Generate an SBOM for the exact release candidate from the resolved
  frontend and backend dependency inventories, including transitive
  dependencies and runtime image/package dependencies where applicable. Scan
  those resolved versions against known vulnerabilities. Record the SBOM,
  scan output, scanner and advisory data version or timestamp, and artifact
  digest together. Block promotion on a missing/incomplete SBOM or scan, an
  untriaged finding, or any unresolved **High or Critical** dependency finding.
  Rebuild, regenerate the SBOM, and rescan after remediation. Approved tooling,
  severity source, formats, and evidence storage are pending ARC-OQ-004.

## Staging and production

- [ ] Before provisioning, approve provider, region, tiers, budget, backup
  and PITR capabilities, the designated operator, and ownership of production
  access, Terraform state, encryption keys, and secret rotation (ARC-OQ-001,
  ARC-OQ-002, ARC-OQ-010, ARC-OQ-013, OQ-009). No live provisioning or provider
  validation is implied here.
- [ ] Once approved, configure Terraform for separate staging and production
  with isolated identities, network boundaries, databases, secrets, and email
  settings. Set up approved encrypted, access-controlled remote state with
  locking and separate state for each environment. Review the plan for each
  environment, apply staging first, and verify the one HTTPS origin, private
  managed MySQL with TLS, backups, and operator monitoring. Use synthetic
  staging data. Require operator approval of the production plan and recheck
  controls after apply. Keep credentials out of Git and release evidence.
- [ ] Rehearse app rollback in staging: apply backward-compatible migrations,
  test the candidate, then redeploy the pinned prior app artifact **against the
  migrated schema** and verify health, routing, and supported reads and writes.
  Include records written by the candidate where applicable. Keep the measured
  result and both artifact digests. Do not promote a migration that breaks the
  prior app. In production, revert the app artifact on rollback, leave the DB
  in place, and resolve schema problems with a reviewed fix-forward migration.
  Do not routinely downgrade or restore the database for app rollback.

## Recovery rehearsal

- [ ] After provider settings and drill ownership are approved, provision an
  isolated recovery environment with no production traffic or outbound email.
  Seed identifiable synthetic commits at recorded UTC commit times before the
  simulated failure. Record when service is lost and the failure point; restore
  managed MySQL to the selected pre-failure point into a separate instance.
  Compare restored commit IDs to the seed ledger and record the newest verified
  recoverable commit. Do not overwrite the source instance.
- [ ] Before declaring recovery complete, verify the recovered app's health
  and, once the domain modules exist, verify owner/staff access and revocation,
  transactions and their audit trail, budgets and alert deduplication, and
  monthly report totals and CSV against the known fixture. Include records
  already due for deletion and records on hold. While still isolated, apply the
  approved retention, deletion, and hold rules and verify that expired records
  are not re-exposed through app, audit, reports, or export and that held records
  are preserved. Do not declare recovery verified if any applicable workflow or
  retention check is pending or fails.
- [ ] Record actual **RPO** (failure point minus newest verified recoverable
  commit; target ≤1 hour) and **RTO** (service loss to verified application
  availability including the checks above; target ≤4 hours). Save restore
  timestamps, measured gaps, and verification results; address and repeat any
  missed target. PITR is for recovery, not routine rollback. Provider drill
  results remain pending.

## Operator verification

- [ ] Configure staging and production dashboards and approved thresholds for
  request volume, error rates, workflow latency, MySQL pool saturation and
  checkout pressure, email submission/delivery failures, and backup health
  (success, failure, and age of last good backup). Review them with the named
  operator; document dashboard and incident runbook locations.
- [ ] Send a controlled staging test alert through the configured route to the
  named operator. Record trigger, delivery, acknowledgement, and escalation
  checks. Verify coverage of availability, error/latency thresholds, DB
  pressure, email failures, and backup failures before production sign-off.
- [ ] Confirm least-privilege telemetry access and approved retention and
  expiry, and verify telemetry excludes secrets, raw sensitive URLs, financial
  payloads, and CSV contents. Correlate sanitized logs with request IDs and
  route templates; distributed tracing is not needed at launch.

## Launch sign-off

- [ ] Track evidence and explicit acceptance for each PRD Must requirement:
  PRD-FR-001 through PRD-FR-009, PRD-NFR-001 through PRD-NFR-005, and
  FEAT-001 through FEAT-004. Do not infer acceptance from scaffold checks.
- [ ] Obtain owner and finance staff validation of an equivalent monthly
  reporting run. Reconcile the report and CSV totals and capture elapsed time
  against the agreed manual baseline. Performance, concurrency, and usability
  evidence must use the approved workload and acceptance conditions.
- [ ] Approve and verify retention/deletion rules, authorized audit access, and
  backup and hold handling before launch (ARC-OQ-007). Approve business
  currency, precision, calendar, time zone, and entry cutover before enabling
  finance writes (OQ-002, ARC-OQ-006); do not use prototype defaults.
- [ ] Obtain approval for rollout, training, spending, and support ownership
  (OQ-009, ARC-OQ-010). Record who can go/no-go or roll back, when to stop
  promotion, and who supports the launch. Promote only with every applicable
  gate verified and recorded; no rollout or provider gates are signed off here.
