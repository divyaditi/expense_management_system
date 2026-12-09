import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import { foundationSeed } from '../../support/foundation';

const release = foundationSeed('FAC-003', 'release-evidence').test_harness;

test('Leave unresolved release gates pending', { tag: ['@FEAT-000', '@FAC-003'] }, async () => {
  let runbook: string;

  await test.step('Given a required staging capability, domain workflow, data rule, or workload has not been approved or is unavailable', async () => {
    const architecture = readFileSync(resolve(__dirname, '../../../docs/ard.md'), 'utf8');
    expect(architecture).toMatch(/^\| ARC-OQ-007 \|.*\| Open \|/m);
  });
  await test.step('When the release reviewer assesses the affected gate', async () => {
    runbook = readFileSync(resolve(__dirname, '../../../docs/release-readiness.md'), 'utf8');
  });
  await test.step('Then the gate remains pending and does not count toward release sign-off', async () => {
    expect(runbook.replace(/\s+/g, ' ')).toContain(`Provider drill results remain ${release.unavailable_or_unapproved_gate_status}.`);
    expect(runbook).toMatch(/Pending means no release credit/i);
    expect(runbook).toMatch(/Promote only with every applicable\s+gate verified and recorded/i);
  });
  await test.step('And a local smoke check or synthetic timeline is not accepted as proof of staging rollback or recovery', async () => {
    expect(runbook).toMatch(/local scaffold checks do not demonstrate managed-environment readiness/i);
    expect(runbook).toMatch(/^- \[ \] Rehearse app rollback in staging:[\s\S]*Keep the measured\s+result and both artifact digests/im);
    expect(runbook).toMatch(/^- \[ \] Record actual \*\*RPO\*\*[\s\S]*Save restore\s+timestamps, measured gaps, and verification results/im);
  });
});
