import { expect, type Locator, type Page } from '@playwright/test';
import { activeEntries, recordsSeed, showTransactions, tabTo, test } from '../../support/records';

const fac = 'FAC-001';
test.use({ criterion: fac });

const invalid = recordsSeed(fac, 'invalid-cable-organizer').request_body;
const incomplete = recordsSeed(fac, 'incomplete-cable-organizer').request_body;
const initial = [recordsSeed(fac, 'printer-paper').transaction, recordsSeed(fac, 'may-income').transaction];
const month = invalid.transaction_date.slice(0, 7);

async function expectFeedback(field: Locator) {
  await expect(field).toHaveAttribute('aria-invalid', 'true');
  await expect(field).toHaveAccessibleDescription(/\S/);
}

test('A keyboard user can find and correct unsaved transaction errors', {
  tag: ['@FEAT-002', '@FAC-001', '@prototype_finance_rules'],
}, async ({ workspace }) => {
  let staff: Page;
  let before: Awaited<ReturnType<typeof activeEntries>>;
  let dialog: Locator;
  let amount: Locator;
  let category: Locator;
  let date: Locator;
  let description: Locator;
  let save: Locator;

  await test.step('Given a staff member is viewing May 2030 transactions under the non-production finance rules', async () => {
    staff = await workspace.signIn('staff-session');
    await showTransactions(staff, month);
    before = await activeEntries(staff.request, month);
    expect(before).toHaveLength(initial.length);
    expect(before).toEqual(expect.arrayContaining(initial));
  });

  await test.step('When the staff member opens the new transaction form using the keyboard', async () => {
    await tabTo(staff, staff.getByRole('button', { name: 'Add transaction', exact: true }));
    await staff.keyboard.press('Enter');
    dialog = staff.getByRole('dialog', { name: 'Add transaction' });
    amount = dialog.getByLabel(/^Amount/);
    category = dialog.getByRole('combobox', { name: 'Expense category' });
    date = dialog.getByLabel('Date', { exact: true });
    description = dialog.getByLabel('Description (optional)', { exact: true });
    save = dialog.getByRole('button', { name: 'Save transaction' });
  });

  await test.step('Then focus moves into the form and remains in the dialog while it is open', async () => {
    await expect(dialog).toBeVisible();
    const type = dialog.getByRole('combobox', { name: 'Type', exact: true });
    await expect(type).toBeFocused();
    await staff.keyboard.press('Shift+Tab');
    await expect(save).toBeFocused();
    await staff.keyboard.press('Tab');
    await expect(type).toBeFocused();
  });

  await test.step('When the staff member enters Cable organizer with zero amount and no category and submits using the keyboard', async () => {
    await date.fill(invalid.transaction_date);
    await tabTo(staff, amount);
    await staff.keyboard.insertText(invalid.amount);
    await tabTo(staff, description);
    await staff.keyboard.insertText(invalid.description);
    await expect(category).toHaveValue('');
    await tabTo(staff, save);
    await staff.keyboard.press('Enter');
  });

  await test.step('Then the Amount and Category fields each have associated feedback', async () => {
    await expectFeedback(amount);
    await expectFeedback(category);
  });

  await test.step('And focus moves to the first field with an error and the entered description is retained', async () => {
    await expect(amount).toBeFocused();
    await expect(description).toHaveValue(invalid.description);
  });

  await test.step('When the staff member corrects the amount and selects Supplies but submits without a date', async () => {
    await staff.keyboard.press('ControlOrMeta+A');
    await staff.keyboard.insertText(incomplete.amount);
    await tabTo(staff, category);
    await staff.keyboard.press('Home');
    await staff.keyboard.press('ArrowDown');
    await expect(category).toHaveValue(incomplete.category_id);
    await date.clear();
    await tabTo(staff, save);
    await staff.keyboard.press('Enter');
  });

  await test.step('Then the Date field has associated feedback and receives focus', async () => {
    await expectFeedback(date);
    await expect(date).toBeFocused();
  });

  await test.step('When the staff member closes the form and refreshes May', async () => {
    await staff.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await staff.reload();
    await expect(staff.getByRole('table', { name: `Transactions for ${month}` })).toBeVisible();
  });

  await test.step('Then there is no Cable organizer entry and the active records are unchanged', async () => {
    await expect(staff.getByRole('cell', { name: invalid.description, exact: true })).toHaveCount(0);
    expect(await activeEntries(staff.request, month)).toEqual(before);
  });
});
