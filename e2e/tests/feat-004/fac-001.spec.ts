import type { Locator, Page } from '@playwright/test';
import {
  april, editExpense, emptyJune, entryRow, expect, expectBudget, expectBudgets, expectNoLimits,
  june, may, openTransaction, saveLimit, scenario, showBudgets, showTransactions, tabTo, test,
} from '../../support/budgets';

for (const [title, setter, editor, firstScope, secondScope] of [
  ['Staff can edit both limits set by the owner', 'owner', 'staff', 'Whole business', 'Travel'],
  ['The owner can edit both limits set by staff', 'staff', 'owner', 'Travel', 'Whole business'],
] as const) {
  test(...scenario('FAC-001', title, async (workspace, steps) => {
    let settingPage: Page;
    let editingPage: Page;
    const original = workspace.record('set-limit').budget_request.limit;
    const limits = { 'Whole business': workspace.record('edit-business-limit').budget_request.limit,
      Travel: workspace.record('edit-travel-limit').budget_request.limit };
    await steps([
      async () => {
        settingPage = await workspace.signIn(setter);
        editingPage = await workspace.signIn(editor);
        expect(settingPage.context()).not.toBe(editingPage.context());
      },
      async () => emptyJune(settingPage),
      async () => {
        for (const scope of ['Whole business', 'Travel']) await saveLimit(settingPage, scope, original);
      },
      async () => {
        await showBudgets(editingPage, june);
        for (const scope of ['Whole business', 'Travel']) await expectBudget(editingPage, scope, '0.00', original);
      },
      async () => saveLimit(editingPage, firstScope, limits[firstScope], true),
      async () => {
        await showBudgets(settingPage, june);
        await expectBudget(settingPage, secondScope, '0.00', original);
      },
      async () => saveLimit(editingPage, secondScope, limits[secondScope], true),
      async () => {
        await showBudgets(settingPage, june);
        await expectBudget(settingPage, 'Whole business', '0.00', limits['Whole business']);
        await expectBudget(settingPage, 'Travel', '0.00', limits.Travel);
      },
    ]);
  }));
}

test(...scenario('FAC-001', 'Editing, moving and deleting an expense updates only affected usage', async (workspace, steps) => {
  let staff: Page;
  let aprilView: Page;
  const train = workspace.record('may-train-fare').transaction.description;
  const mayBudgets = workspace.record('may-usage-budgets').budgets;
  const aprilBudgets = workspace.record('april-budgets').budgets;
  const withUsage = (rows: typeof mayBudgets, ...used: string[]) => rows.map((row, index) => ({ ...row, used: used[index] }));
  await steps([
    async () => { staff = await workspace.signIn('staff'); },
    async () => {
      await showTransactions(staff, may);
      await expect(entryRow(staff, workspace.record('may-income').transaction.description)).toBeVisible();
      await expect(entryRow(staff, workspace.record('may-deleted-travel').transaction.description)).toHaveCount(0);
    },
    async () => {
      aprilView = await staff.context().newPage();
      await showBudgets(staff, may);
      await showBudgets(aprilView, april);
    },
    async () => expectBudgets(staff, mayBudgets),
    async () => expectBudgets(aprilView, aprilBudgets),
    async () => editExpense(workspace, staff, may, train, 'edit-train-fare'),
    async () => {
      await showBudgets(staff, may);
      await expectBudgets(staff, withUsage(mayBudgets, '65.00', '45.00', '20.00'));
    },
    async () => {
      await editExpense(workspace, staff, may, train, 'move-train-fare-to-supplies');
      await expect(entryRow(staff, train).getByRole('cell', { name: '2030-05-01', exact: true })).toBeVisible();
    },
    async () => {
      await showBudgets(staff, may);
      await expectBudgets(staff, withUsage(mayBudgets, '65.00', '0.00', '65.00'));
    },
    async () => editExpense(workspace, staff, may, train, 'move-train-fare-to-april'),
    async () => {
      await showBudgets(staff, may);
      await expectBudgets(staff, withUsage(mayBudgets, '20.00', '0.00', '20.00'));
    },
    async () => {
      await showBudgets(aprilView, april);
      await expectBudgets(aprilView, withUsage(aprilBudgets, '55.00', '55.00'));
    },
    async () => {
      const owner = await workspace.signIn('owner');
      await showTransactions(owner, april);
      const dialog = await openTransaction(owner, train, 'Delete');
      const transactionId = workspace.record('may-train-fare').transaction.id;
      const [request] = await Promise.all([
        owner.waitForRequest((candidate) => candidate.method() === 'DELETE'
          && new URL(candidate.url()).pathname === `/api/v1/transactions/${transactionId}`),
        dialog.getByRole('button', { name: 'Delete transaction', exact: true }).click(),
      ]);
      expect(request.headers()['if-match']).toBe(workspace.record('delete-train-fare').request_headers['If-Match']);
      await expect(owner.getByText('Transaction deleted and removed from active totals.', { exact: true })).toBeVisible();
    },
    async () => {
      await showBudgets(aprilView, april);
      await expectBudgets(aprilView, aprilBudgets);
    },
    async () => {
      await showBudgets(staff, may);
      await expectBudgets(staff, withUsage(mayBudgets, '20.00', '0.00', '20.00'));
    },
  ]);
}));

test(...scenario('FAC-001', 'A keyboard user can correct an invalid budget limit', async (workspace, steps) => {
  let staff: Page;
  let trigger: Locator;
  let dialog: Locator;
  let scope: Locator;
  let amount: Locator;
  let save: Locator;
  await steps([
    async () => {
      staff = await workspace.signIn('staff');
      await emptyJune(staff);
      trigger = staff.getByRole('button', { name: 'Set budget limit', exact: true });
    },
    async () => {
      await tabTo(staff, trigger);
      await staff.keyboard.press('Enter');
      dialog = staff.getByRole('dialog', { name: 'Set budget limit', exact: true });
      scope = dialog.getByLabel('Budget scope');
      amount = dialog.getByLabel(/^Limit amount/);
      save = dialog.getByRole('button', { name: 'Save limit', exact: true });
    },
    async () => {
      await expect(scope).toBeFocused();
      await staff.keyboard.press('Shift+Tab');
      await expect(save).toBeFocused();
      await staff.keyboard.press('Tab');
      await expect(scope).toBeFocused();
    },
    async () => {
      await expect(scope).toContainText('Travel');
      await staff.keyboard.press('End');
      await expect(scope).toHaveValue(`category:${workspace.record('travel').category.id}`);
      await tabTo(staff, amount);
      await staff.keyboard.type(workspace.record('invalid-limit').budget_request.limit);
      await tabTo(staff, save);
      await staff.keyboard.press('Enter');
    },
    async () => {
      await expect(amount).toBeFocused();
      await expect(amount).toHaveAttribute('aria-invalid', 'true');
      await expect(amount).toHaveAccessibleDescription(/enter a positive amount/i);
    },
    async () => {
      await expect(scope).toHaveValue(`category:${workspace.record('travel').category.id}`);
      const fresh = await staff.context().newPage();
      try {
        await showBudgets(fresh, june);
        await expectNoLimits(fresh);
      } finally {
        await fresh.close();
      }
    },
    async () => {
      await expect(amount).toBeFocused();
      await staff.keyboard.press('ControlOrMeta+A');
      await staff.keyboard.type(workspace.record('set-limit').budget_request.limit);
      await tabTo(staff, save);
      await staff.keyboard.press('Enter');
    },
    async () => {
      await expect(staff.getByText('Budget limit saved.', { exact: true })).toBeVisible();
      await expect(dialog).toBeHidden();
      await expect(trigger).toBeFocused();
      await expectBudget(staff, 'Travel', '0.00', '100.00');
    },
  ]);
}));
