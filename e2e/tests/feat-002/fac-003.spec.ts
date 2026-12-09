import { expect, type APIResponse, type Page } from '@playwright/test';
import { confirmEdit, recordsSeed, showTransactions, test } from '../../support/records';

const fac = 'FAC-003';
test.use({ criterion: fac });

const denial = recordsSeed(fac, 'default-audit-denial').test_harness;
const denied = recordsSeed(fac, 'denied-reviewer-session').test_harness;
const printer = recordsSeed(fac, 'printer-paper').transaction;
const newer = recordsSeed(fac, 'newer-printer-paper').expected_transaction;
const edit = recordsSeed(fac, 'printer-paper-edit-event').audit_event;
const auditPath = '/api/v1/transaction-audit';

test('A signed-in reviewer without approval cannot read audit history', {
  tag: ['@FEAT-002', '@FAC-003'],
}, async ({ workspace }) => {
  let staff: Page;
  let casey: Page;
  let direct: APIResponse;

  await test.step('Given no reviewer roles have been approved or enabled in this workspace', async () => {
    staff = await workspace.signIn('staff-session');
    const capability = await staff.request.get(`${auditPath}/capability`);
    await expect(capability).toBeOK();
    expect(await capability.json()).toEqual({ can_review: false });
  });

  await test.step("And Riley Staff's confirmed change to Printer paper from 40.00 to 55.00 has recorded audit evidence", async () => {
    await workspace.control('audit-clock', 'POST', { at: denial.setup_clock });
    await showTransactions(staff, printer.transaction_date.slice(0, 7));
    await confirmEdit(staff, printer, newer.amount);
    const evidence = await workspace.control('audit-evidence');
    expect(evidence).toEqual([{ ...edit, id: expect.any(String) }]);
  });

  await test.step('When Casey Staff signs in separately, opens the audit page and attempts to read audit history directly', async () => {
    casey = await workspace.signIn('denied-reviewer-session');
    await casey.goto('/audit');
    direct = await casey.request.get(auditPath);
  });

  await test.step('Then the navigation does not offer audit history and both attempts are denied without exposing transaction values', async () => {
    await expect(casey.getByRole('heading', { name: 'Access denied' })).toBeVisible();
    await expect(casey.getByRole('link', { name: 'Audit history', exact: true })).toHaveCount(0);
    expect(direct.status()).toBe(denied.expected_default_status);
    expect(await direct.json()).toEqual({ code: 'forbidden', message: 'Access denied.', request_id: expect.any(String) });
    for (const value of [printer.description, printer.amount, newer.amount, printer.transaction_date]) {
      await expect(casey.getByRole('main')).not.toContainText(value);
      expect(await direct.text()).not.toContain(value);
    }
  });
});
