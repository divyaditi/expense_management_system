import type { Page } from '@playwright/test';
import {
  addExpense, crossing, editExpense, emptyJune, expect, expectAlerts, expectBudget, expectBudgets,
  expectMailUnchanged, expectOriginalAlerts, june, may, saveLimit, scenario, showAlerts, showBudgets, test, verifyMail,
} from '../../support/budgets';

const bothScopes = ['Whole business', 'Travel'];
const warnings: [string, number][] = bothScopes.map((scope) => [scope, 80]);

test(...scenario('FAC-002', 'Both roles see distinct warnings and limit alerts at the exact thresholds', async (workspace, steps) => {
  let owner: Page;
  let staff: Page;
  let firstWarnings: Awaited<ReturnType<typeof showAlerts>>;
  let latest: Awaited<ReturnType<typeof showAlerts>>[];
  await steps([
    async () => {
      owner = await workspace.signIn('owner');
      staff = await workspace.signIn('staff');
      expect(owner.context()).not.toBe(staff.context());
    },
    async () => {
      await showBudgets(staff, may);
      await expectBudgets(staff, workspace.record('may-threshold-budgets').budgets);
    },
    async () => expectAlerts(staff, await showAlerts(staff), may, []),
    async () => {
      await workspace.control('clock', 'POST', { checkpoint: 'may_first_save' });
      await addExpense(workspace, staff, may, 'travel-cent');
    },
    async () => {
      firstWarnings = await showAlerts(staff);
      await expectAlerts(staff, firstWarnings, may, warnings);
      await expectAlerts(owner, await showAlerts(owner), may, warnings);
      await showBudgets(staff, may);
      for (const scope of bothScopes) await expectBudget(staff, scope, '80.00', '100.00');
    },
    async () => {
      await workspace.control('clock', 'POST', { checkpoint: 'may_second_save' });
      await addExpense(workspace, owner, may, 'travel-twenty');
    },
    async () => {
      latest = [];
      for (const page of [owner, staff]) {
        const events = await showAlerts(page);
        await expectAlerts(page, events, may, crossing(...bothScopes));
        latest.push(events);
      }
      await showBudgets(staff, may);
      for (const scope of bothScopes) await expectBudget(staff, scope, '100.00', '100.00');
    },
    async () => {
      for (const events of latest) expectOriginalAlerts(events.filter(({ month, threshold }) => month === may && threshold === 80), firstWarnings);
    },
  ]);
}));

test(...scenario('FAC-002', 'Reaching the business threshold does not warn for a category below it', async (workspace, steps) => {
  let owner: Page;
  let staff: Page;
  let afterMove: Awaited<ReturnType<typeof showAlerts>>;
  await steps([
    async () => {
      owner = await workspace.signIn('owner');
      await showBudgets(owner, may);
      await expectBudgets(owner, [...workspace.record('may-threshold-budgets').budgets,
        ...workspace.record('may-empty-supplies-budget').budgets]);
    },
    async () => addExpense(workspace, owner, may, 'supplies-cent'),
    async () => expectAlerts(owner, await showAlerts(owner), may, [['Whole business', 80]]),
    async () => {
      staff = await workspace.signIn('staff');
      await editExpense(workspace, staff, may, workspace.record('supplies-cent').transaction_request.description, 'move-cent-to-travel');
    },
    async () => {
      afterMove = await showAlerts(staff);
      await expectAlerts(staff, afterMove, may, warnings);
    },
    async () => {
      expect(afterMove.filter(({ month, scope_label }) => month === may && scope_label === 'Whole business')).toHaveLength(1);
      expect(afterMove.filter(({ month, scope_label }) => month === may && scope_label === 'Supplies')).toHaveLength(0);
    },
  ]);
}));

test(...scenario('FAC-002', 'Budget workflows produce in-app alerts but never email', async (workspace, steps) => {
  let owner: Page;
  let staff: Page;
  let baseline: Awaited<ReturnType<typeof verifyMail>>;
  let ownerAlerts: Awaited<ReturnType<typeof showAlerts>>;
  let staffAlerts: Awaited<ReturnType<typeof showAlerts>>;
  await steps([
    async () => {
      owner = await workspace.signIn('owner');
      staff = await workspace.signIn('staff');
      baseline = await verifyMail(workspace);
    },
    async () => emptyJune(owner),
    async () => {
      for (const scope of bothScopes) await saveLimit(owner, scope, workspace.record('set-limit').budget_request.limit);
    },
    async () => {
      await showBudgets(staff, june);
      await saveLimit(staff, 'Whole business', workspace.record('edit-business-limit').budget_request.limit, true);
      await saveLimit(staff, 'Whole business', workspace.record('restore-limit').budget_request.limit, true);
    },
    async () => {
      await workspace.control('clock', 'POST', { checkpoint: 'june_crossing' });
      await addExpense(workspace, staff, june, 'june-direct-crossing');
      [ownerAlerts, staffAlerts] = await Promise.all([showAlerts(owner), showAlerts(staff)]);
    },
    async () => {
      await expectAlerts(owner, ownerAlerts, june, crossing(...bothScopes));
      await expectAlerts(staff, staffAlerts, june, crossing(...bothScopes));
    },
    async () => expectMailUnchanged(workspace, baseline),
  ]);
}));

test(...scenario('FAC-002', 'Lowering a budget limit triggers in-app alerts without sending email', async (workspace, steps) => {
  let owner: Page;
  let staff: Page;
  let baseline: Awaited<ReturnType<typeof verifyMail>>;
  const higher = workspace.record('set-limit-at-150').budget_request.limit;
  const expense = workspace.record('june-direct-crossing').transaction_request.amount!;
  await steps([
    async () => {
      owner = await workspace.signIn('owner');
      staff = await workspace.signIn('staff');
      baseline = await verifyMail(workspace);
    },
    async () => {
      await expectAlerts(staff, await showAlerts(staff), june, []);
      await emptyJune(owner);
    },
    async () => saveLimit(owner, 'Whole business', higher),
    async () => {
      await workspace.control('clock', 'POST', { checkpoint: 'june_crossing' });
      await addExpense(workspace, staff, june, 'june-direct-crossing');
    },
    async () => {
      await showBudgets(owner, june);
      await expectBudget(owner, 'Whole business', expense, higher);
      expect(Number(expense) / Number(higher)).toBeLessThan(0.8);
      await expectAlerts(staff, await showAlerts(staff), june, []);
    },
    async () => {
      await showBudgets(staff, june);
      await saveLimit(staff, 'Whole business', workspace.record('restore-limit').budget_request.limit, true);
    },
    async () => {
      for (const page of [owner, staff]) await expectAlerts(page, await showAlerts(page), june, crossing('Whole business'));
    },
    async () => expectMailUnchanged(workspace, baseline),
  ]);
}));
