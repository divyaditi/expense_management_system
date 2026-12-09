import { expect, type Locator, type Page, type Response } from '@playwright/test';
import {
  activeEntries, openTransaction, recordsSeed, showTransactions, spendingInCents, test, transactionMutation,
} from '../../support/records';

const fac = 'FAC-004';
test.use({ criterion: fac });

const failure = recordsSeed(fac, 'audit-write-failure').test_harness;
const train = recordsSeed(fac, 'train-fare').transaction;
const printer = recordsSeed(fac, 'printer-paper').transaction;
const move = recordsSeed(fac, 'train-fare-move').request_body;
const april = train.transaction_date.slice(0, 7);
const may = move.transaction_date.slice(0, 7);
const baseline = recordsSeed(fac, 'reporting-expectations').test_harness.baseline;

test('Failure to record the audit event rolls back an expense move', {
  tag: ['@FEAT-002', '@FAC-004', '@controlled_write_failure'],
}, async ({ workspace }) => {
  let staff: Page;
  let before: Awaited<ReturnType<typeof activeEntries>>[];
  let after: Awaited<ReturnType<typeof activeEntries>>[];
  let auditBefore: unknown;
  let dialog: Locator;
  let response: Response;

  await test.step('Given a disposable transactional workspace can fail the next audit write during an expense move', async () => {
    staff = await workspace.signIn('staff-session');
    await showTransactions(staff, april);
    expect(await workspace.control('reject-audit-write', 'POST')).toEqual({ armed: true });
  });

  await test.step('And Train fare and its related records are captured before the move', async () => {
    before = await Promise.all([activeEntries(staff.request, april), activeEntries(staff.request, may)]);
    expect(before[0]).toContainEqual(train);
    expect(before[1]).toContainEqual(printer);
    auditBefore = await workspace.control('audit-evidence');
    expect(auditBefore).toEqual([]);
  });

  await test.step('When the staff member moves Train fare from April Travel to May Supplies and the audit write fails', async () => {
    dialog = await openTransaction(staff, train.description, 'Edit');
    await dialog.getByLabel('Date', { exact: true }).fill(move.transaction_date);
    await dialog.getByRole('combobox', { name: 'Expense category' }).selectOption(move.category_id);
    response = await transactionMutation(staff, 'PATCH', train.id, dialog.getByRole('button', { name: 'Save transaction' }));
  });

  await test.step('Then the move is not confirmed and the workspace reports a failure without exposing internal details', async () => {
    expect(response.status()).toBe(failure.expected_api_status);
    expect(await response.json()).toEqual({ code: 'service_unavailable', message: 'Service unavailable.', request_id: expect.any(String) });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole('alert')).toHaveText('Could not confirm the change. Check the transaction list before trying again.');
  });

  await test.step('And a fresh read shows the original date, category, amount and version with no new audit event', async () => {
    after = await Promise.all([activeEntries(staff.request, april), activeEntries(staff.request, may)]);
    expect(after[0].filter((entry) => entry.id === train.id)).toEqual([train]);
    expect(after[1].filter((entry) => entry.id === train.id)).toEqual([]);
    expect(await workspace.control('audit-evidence')).toEqual(auditBefore);
  });

  await test.step("And neither month's active spending changes, and any installed budget records remain unchanged", async () => {
    expect(after).toEqual(before);
    expect(spendingInCents(after[0])).toBe(BigInt(baseline['2030-04'].spending.replace('.', '')));
    expect(spendingInCents(after[1])).toBe(BigInt(baseline['2030-05'].spending.replace('.', '')));
  });
});
