import { expect, type Locator, type Page, type Response } from '@playwright/test';
import {
  activeEntries, confirmEdit, currency, entryRow, openTransaction, recordsSeed, showTransactions, test,
  transactionMutation,
} from '../../support/records';

const fac = 'FAC-002';
test.use({ criterion: fac });

const mileage = recordsSeed(fac, 'mileage');
const stationery = recordsSeed(fac, 'stationery');
const printer = recordsSeed(fac, 'printer-paper').transaction;
const newer = recordsSeed(fac, 'newer-printer-paper').expected_transaction;
const stale = recordsSeed(fac, 'stale-printer-paper');
const month = printer.transaction_date.slice(0, 7);

function categoryName(page: Page, name: string) {
  return page.getByRole('rowheader', { name, exact: true });
}

async function saveCategory(page: Page, name: string, original?: string) {
  const action = original ? 'Rename category' : 'Add category';
  await page.getByRole('button', { name: original ? `Rename ${original}` : action, exact: true }).click();
  const dialog = page.getByRole('dialog', { name: action });
  await dialog.getByLabel('Category name').fill(name);
  await dialog.getByRole('button', { name: 'Save category' }).click();
  await expect(page.getByText(original ? `Category renamed to ${name}.` : `Category ${name} added.`, { exact: true })).toBeVisible();
}

test('Both roles can create and rename shared categories', { tag: ['@FEAT-002', '@FAC-002'] }, async ({ workspace }) => {
  let owner: Page;
  let staff: Page;

  await test.step('Given the owner and a staff member have separate sessions in the same workspace', async () => {
    owner = await workspace.signIn('owner-session');
    staff = await workspace.signIn('staff-session');
    await Promise.all([owner.goto('/categories'), staff.goto('/categories')]);
    await expect(owner.getByRole('table', { name: 'Expense categories' })).toBeVisible();
    await expect(staff.getByRole('table', { name: 'Expense categories' })).toBeVisible();
  });

  await test.step('When the owner creates Mileage', async () => {
    await saveCategory(owner, mileage.create_request_body.name);
  });

  await test.step('Then the staff member sees Mileage on a fresh read', async () => {
    await staff.reload();
    await expect(categoryName(staff, mileage.create_request_body.name)).toBeVisible();
  });

  await test.step('When the owner renames Mileage to Local mileage', async () => {
    await saveCategory(owner, mileage.rename_request_body.name, mileage.create_request_body.name);
  });

  await test.step('Then the staff member sees Local mileage and no longer sees Mileage on a fresh read', async () => {
    await staff.reload();
    await expect(categoryName(staff, mileage.rename_request_body.name)).toBeVisible();
    await expect(categoryName(staff, mileage.create_request_body.name)).toHaveCount(0);
  });

  await test.step('When the staff member creates Stationery', async () => {
    await saveCategory(staff, stationery.create_request_body.name);
  });

  await test.step('Then the owner sees Stationery on a fresh read', async () => {
    await owner.reload();
    await expect(categoryName(owner, stationery.create_request_body.name)).toBeVisible();
  });

  await test.step('When the staff member renames Stationery to Office stationery', async () => {
    await saveCategory(staff, stationery.rename_request_body.name, stationery.create_request_body.name);
  });

  await test.step('Then the owner sees Office stationery and no longer sees Stationery on a fresh read', async () => {
    await owner.reload();
    await expect(categoryName(owner, stationery.rename_request_body.name)).toBeVisible();
    await expect(categoryName(owner, stationery.create_request_body.name)).toHaveCount(0);
  });
});

const staleScenarios = [
  {
    title: 'An older edit cannot replace a newer transaction',
    given: 'Given the staff member opens Printer paper for editing before the owner updates it to 55.00',
    when: 'When the staff member tries to save the older edit at 60.00',
    freshRead: 'And a fresh read still shows Printer paper at 55.00',
    action: 'Edit', method: 'PATCH', submit: 'Save transaction',
  },
  {
    title: 'An older delete cannot remove a newer transaction',
    given: 'Given the staff member opens the confirmation to delete Printer paper before the owner updates it to 55.00',
    when: 'When the staff member confirms the older deletion',
    freshRead: 'And a fresh read still shows Printer paper as an active expense at 55.00',
    action: 'Delete', method: 'DELETE', submit: 'Delete transaction',
  },
] as const;

for (const scenario of staleScenarios) {
  test(scenario.title, { tag: ['@FEAT-002', '@FAC-002'] }, async ({ workspace }) => {
    let owner: Page;
    let staff: Page;
    let dialog: Locator;
    let response: Response;

    await test.step(scenario.given, async () => {
      staff = await workspace.signIn('staff-session');
      owner = await workspace.signIn('owner-session');
      await Promise.all([showTransactions(staff, month), showTransactions(owner, month)]);
      dialog = await openTransaction(staff, printer.description, scenario.action);
      await expect(dialog).toBeVisible();
      await confirmEdit(owner, printer, newer.amount);
    });

    await test.step(scenario.when, async () => {
      if (scenario.action === 'Edit') await dialog.getByLabel(/^Amount/).fill(stale.edit_request_body.amount);
      response = await transactionMutation(staff, scenario.method, printer.id,
        dialog.getByRole('button', { name: scenario.submit }));
    });

    await test.step('Then the staff member is told the record changed and must review the current record before trying again', async () => {
      expect(response.status()).toBe(stale.test_harness.expected_api_status);
      expect(await response.json()).toMatchObject({ code: stale.test_harness.expected_error_code });
      await expect(dialog.getByRole('alert')).toHaveText(/transaction changed.*review the refreshed list before trying again/i);
      await expect(dialog.getByRole('button', { name: scenario.submit })).toBeDisabled();
    });

    await test.step(scenario.freshRead, async () => {
      await staff.reload();
      const row = entryRow(staff, printer.description);
      await expect(row.getByRole('cell', { name: `${currency} ${newer.amount}`, exact: true })).toBeVisible();
      expect((await activeEntries(staff.request, month)).find((entry) => entry.id === printer.id)).toEqual(newer);
    });
  });
}
