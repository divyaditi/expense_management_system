import type { Locator, Page } from '@playwright/test';
import {
  addExpense, confirmAdded, controls, crossing, editExpense, entryRow, expect, expectAlerts, expectBudget,
  expectBudgets, expectOriginalAlerts, june, may, prepareExpense, saveLimit, scenario, showAlerts,
  showBudgets, showTransactions, test,
} from '../../support/budgets';

const scopes = ['Whole business', 'Travel'];

test(...scenario('FAC-003', 'A direct jump records both thresholds in each scope for the new month', async (workspace, steps) => {
  let staff: Page;
  let finalAlerts: Awaited<ReturnType<typeof showAlerts>>;
  const original = workspace.initialAlerts();
  await steps([
    async () => {
      staff = await workspace.signIn('staff');
      const events = await showAlerts(staff);
      await expectAlerts(staff, events, may, crossing(...scopes));
      expectOriginalAlerts(events, original);
    },
    async () => {
      await expectAlerts(staff, await showAlerts(staff), june, []);
      await showBudgets(staff, june);
      await expectBudgets(staff, workspace.record('june-empty-budgets').budgets);
    },
    async () => {
      await workspace.control('clock', 'POST', { checkpoint: 'june_crossing' });
      await addExpense(workspace, staff, june, 'june-direct-crossing');
    },
    async () => {
      finalAlerts = await showAlerts(staff);
      await expectAlerts(staff, finalAlerts, june, crossing(...scopes));
    },
    async () => expectOriginalAlerts(finalAlerts.filter(({ month }) => month === may), original),
  ]);
}));

test(...scenario('FAC-003', 'Spending and limit recrossings preserve the original alerts', async (workspace, steps) => {
  let staff: Page;
  let owner: Page;
  let afterDescending: Awaited<ReturnType<typeof showAlerts>>;
  let afterAscending: Awaited<ReturnType<typeof showAlerts>>;
  let below: Page;
  let restored: Page;
  const original = workspace.initialAlerts();
  const railPass = workspace.record('may-at-limit').transaction.description;
  const high = workspace.record('raise-limit').budget_request.limit;
  const low = workspace.record('restore-limit').budget_request.limit;
  await steps([
    async () => {
      staff = await workspace.signIn('staff');
      const events = await showAlerts(staff);
      await expectAlerts(staff, events, may, crossing(...scopes));
      expectOriginalAlerts(events, original);
      await showBudgets(staff, may);
      await expectBudgets(staff, workspace.record('may-at-limit-budgets').budgets);
    },
    async () => {
      await editExpense(workspace, staff, may, railPass, 'lower-rail-pass');
      afterDescending = await showAlerts(staff);
      await editExpense(workspace, staff, may, railPass, 'restore-rail-pass');
      afterAscending = await showAlerts(staff);
    },
    async () => {
      expectOriginalAlerts(afterDescending, original);
      expectOriginalAlerts(afterAscending, original);
      await expectAlerts(staff, afterAscending, may, crossing(...scopes));
    },
    async () => {
      owner = await workspace.signIn('owner');
      await showBudgets(owner, may);
      for (const scope of scopes) await saveLimit(owner, scope, high, true);
      below = await owner.context().newPage();
      await showBudgets(below, may);
      await expectBudget(below, 'Travel', '100.00', high);
      for (const scope of scopes) await saveLimit(owner, scope, low, true);
      restored = await owner.context().newPage();
      await showBudgets(restored, may);
    },
    async () => {
      for (const scope of scopes) {
        await expectBudget(below, scope, '100.00', high);
        await expectBudget(restored, scope, '100.00', low, '100%');
      }
    },
    async () => {
      const events = await showAlerts(owner);
      await expectAlerts(owner, events, may, crossing(...scopes));
      expectOriginalAlerts(events, original);
    },
  ]);
}));

test(...scenario('FAC-003', 'Overlapping expense saves cannot duplicate a threshold alert', async (workspace, steps) => {
  const setup = controls.overlapping_expense_writes;
  let first: Page;
  let second: Page;
  const refs = [setup.first_request_ref, setup.second_request_ref];
  const actors = [setup.first_actor_ref, setup.second_actor_ref];
  const signIn = (actor: string) => workspace.signIn(actor === 'owner-session' ? 'owner' : 'staff');
  async function initial() {
    first = await signIn(actors[0]);
    second = await signIn(actors[1]);
    await expectAlerts(first, await showAlerts(first), may, []);
    await showBudgets(first, may);
    await expectBudgets(first, workspace.record('may-threshold-budgets').budgets);
  }
  async function overlap(reverse = false) {
    const cent = await prepareExpense(workspace, first, may, refs[0]);
    const twenty = await prepareExpense(workspace, second, may, refs[1]);
    const [leader, waiter] = reverse ? [twenty, cent] : [cent, twenty];
    expect(await workspace.control('hold-month', 'POST')).toEqual({ armed: true });
    try {
      await leader.click();
      expect(await workspace.control('month-held')).toEqual({ held: true });
      await waiter.click();
      expect(await workspace.control('month-wait')).toEqual({ waiting: true });
    } finally {
      await workspace.control('release-month', 'POST');
    }
    await Promise.all([confirmAdded(first), confirmAdded(second)]);
  }
  async function savedOnce() {
    await showBudgets(first, may);
    for (const scope of scopes) await expectBudget(first, scope, '100.00', '100.00', '100%');
    await showTransactions(second, may);
    for (const ref of refs) {
      const request = workspace.record(ref).transaction_request;
      const row = entryRow(second, request.description);
      await expect(row).toHaveCount(1);
      await expect(row.getByRole('cell', { name: `USD ${request.amount}`, exact: true })).toBeVisible();
    }
  }
  await steps([
    async () => expect(await workspace.control('capabilities')).toEqual({ mysql: true }),
    initial,
    overlap,
    savedOnce,
    async () => {
      await expectAlerts(second, await showAlerts(second), may, crossing(...scopes));
      if (setup.repeat_in_reverse_order_in_fresh_schema) {
        await workspace.reset();
        await initial();
        await overlap(true);
        await savedOnce();
        await expectAlerts(second, await showAlerts(second), may, crossing(...scopes));
      }
    },
  ]);
}));

test(...scenario('FAC-003', 'A failed limit alert rolls back the expense edit and its audit evidence', async (workspace, steps) => {
  let staff: Page;
  let failureDialog: Locator;
  const setup = controls.event_insert_failure;
  const fare = workspace.record(setup.target_ref).transaction;
  const audit = () => workspace.control<any[]>('audit', 'GET', { transaction_id: fare.id });
  await steps([
    async () => expect(await workspace.control('capabilities')).toEqual({ mysql: true }),
    async () => {
      staff = await workspace.signIn('staff');
      await expectAlerts(staff, await showAlerts(staff), may, []);
      await showBudgets(staff, may);
      await expectBudgets(staff, workspace.record('may-threshold-budgets').budgets);
      expect(await workspace.control('fault', 'POST')).toEqual({ armed: true });
    },
    async () => { failureDialog = await editExpense(workspace, staff, may, fare.description, setup.request_ref, false); },
    async () => {
      await expect(failureDialog.getByRole('alert')).toHaveText(/could not confirm|could not save/i);
      await expect(staff.getByText('Transaction updated.', { exact: true })).toHaveCount(0);
      expect(await workspace.control('fault-evidence')).toEqual({ staged_warnings: 1 });
    },
    async () => {
      await showTransactions(staff, may);
      await expect(entryRow(staff, fare.description).getByRole('cell', { name: 'USD 79.99', exact: true })).toBeVisible();
      await showBudgets(staff, may);
      await expectBudgets(staff, workspace.record('may-threshold-budgets').budgets);
      await expectAlerts(staff, await showAlerts(staff), may, []);
    },
    async () => expect(await audit()).toHaveLength(setup.audit_after_failure.matching_edit_count),
    async () => {
      expect(await workspace.control('clear-fault', 'POST')).toEqual({ cleared: true });
      await editExpense(workspace, staff, may, fare.description, setup.request_ref);
    },
    async () => {
      await showTransactions(staff, may);
      await expect(entryRow(staff, fare.description).getByRole('cell', { name: 'USD 100.00', exact: true })).toBeVisible();
      await showBudgets(staff, may);
      for (const scope of scopes) await expectBudget(staff, scope, '100.00', '100.00', '100%');
      await expectAlerts(staff, await showAlerts(staff), may, crossing(...scopes));
    },
    async () => {
      const evidence = await audit();
      const expected = setup.audit_after_retry;
      expect(evidence).toHaveLength(expected.matching_edit_count);
      expect(evidence[0]).toMatchObject({ actor_id: workspace.record(setup.actor_ref).account.id,
        operation: expected.operation, before: expected.before, after: expected.after });
    },
  ]);
}));
