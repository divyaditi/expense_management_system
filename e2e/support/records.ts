import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test as base, type APIRequestContext, type Locator, type Page } from '@playwright/test';
import { recordsOrigin } from './records-origin';

type Seed = typeof import('../fixtures/feat-002-transactions-categories-and-audit-history.seed.json');
type Criterion = keyof Seed['scenarios'];
type RecordRef = keyof Seed['fixture_records'];
type AccountRef = 'owner-session' | 'staff-session' | 'denied-reviewer-session';
type Entry = Seed['fixture_records']['printer-paper']['transaction'] | Seed['fixture_records']['may-income']['transaction'];
type RecordsWorkspace = {
  signIn: (ref: AccountRef) => Promise<Page>;
  control: (path: string, method?: 'GET' | 'POST', params?: Record<string, string>) => Promise<unknown>;
};

const seed: Seed = JSON.parse(readFileSync(resolve(__dirname,
  '../fixtures/feat-002-transactions-categories-and-audit-history.seed.json'), 'utf8'));
export const transactionsPath = '/api/v1/transactions';
export const currency = seed.test_harness.non_production_finance.currency;

export function recordsSeed<Ref extends RecordRef>(fac: Criterion, ref: Ref): Seed['fixture_records'][Ref] {
  if (!seed.scenarios[fac].includes(ref)) throw new Error(`${ref} is not in the seed map for ${fac}`);
  return seed.fixture_records[ref];
}

export const test = base.extend<{ criterion: Criterion; workspace: RecordsWorkspace }>({
  criterion: ['FAC-001', { option: true }],
  workspace: async ({ browser, playwright, criterion }, use, testInfo) => {
    const setup = await playwright.request.newContext({ baseURL: recordsOrigin, ignoreHTTPSErrors: true });
    const contexts: Awaited<ReturnType<typeof browser.newContext>>[] = [];
    const control = async (path: string, method = 'GET', params?: Record<string, string>) => {
      const response = await setup.fetch(`/__records_e2e/${path}`, { method, params });
      await expect(response).toBeOK();
      return response.json();
    };
    try {
      const { password } = await control('seed', 'POST', { fac: criterion });
      await use({
        control,
        signIn: async (ref) => {
          const record = recordsSeed(criterion, ref);
          const context = await browser.newContext({ baseURL: recordsOrigin, ignoreHTTPSErrors: true,
            timezoneId: 'UTC', recordVideo: { dir: testInfo.outputPath('videos') } });
          contexts.push(context);
          const page = await context.newPage();
          await page.clock.setFixedTime(new Date(seed.test_harness.clock.initial_at));
          await page.goto('/sign-in');
          await page.getByLabel('Email', { exact: true }).fill(record.test_harness.email);
          await page.getByLabel('Password', { exact: true }).fill(password);
          await page.getByRole('button', { name: 'Sign in', exact: true }).click();
          await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();
          await expect(page.getByText(`Welcome, ${record.account.name}.`, { exact: true })).toBeVisible();
          return page;
        },
      });
    } finally {
      try {
        await Promise.all(contexts.map(async (context, index) => {
          const videos = context.pages().flatMap((page) => page.video() ?? []);
          await context.close();
          for (const video of videos) {
            await testInfo.attach(`Records session ${index + 1} video`, { path: await video.path(), contentType: 'video/webm' });
          }
        }));
      } finally {
        await setup.dispose();
      }
    }
  },
});

export async function activeEntries(request: APIRequestContext, month: string): Promise<Entry[]> {
  const response = await request.get(transactionsPath, { params: { month } });
  await expect(response).toBeOK();
  const body = await response.json();
  expect(body.month).toBe(month);
  return body.entries;
}

export async function showTransactions(page: Page, month: string) {
  await page.goto('/transactions');
  const selector = page.getByLabel('Reporting month');
  await expect(selector).toBeVisible();
  if (await selector.inputValue() !== month) await selector.fill(month);
  await expect(page.getByRole('table', { name: `Transactions for ${month}` })).toBeVisible();
}

export function entryRow(page: Page, description: string) {
  return page.getByRole('row').filter({ has: page.getByRole('cell', { name: description, exact: true }) });
}

export async function openTransaction(page: Page, description: string, action: 'Edit' | 'Delete') {
  await entryRow(page, description).getByRole('button', { name: `${action} ${description}`, exact: true }).click();
  return page.getByRole('dialog', { name: action === 'Edit' ? 'Edit transaction' : 'Delete transaction?' });
}

export async function transactionMutation(page: Page, method: 'PATCH' | 'DELETE', id: string, submit: Locator) {
  const [response] = await Promise.all([
    page.waitForResponse((candidate) => candidate.request().method() === method
      && new URL(candidate.url()).pathname === `${transactionsPath}/${id}`),
    submit.click(),
  ]);
  return response;
}

export async function confirmEdit(page: Page, entry: Entry, amount: string) {
  const dialog = await openTransaction(page, entry.description, 'Edit');
  await dialog.getByLabel(/^Amount/).fill(amount);
  const response = await transactionMutation(page, 'PATCH', entry.id,
    dialog.getByRole('button', { name: 'Save transaction' }));
  expect(response.ok()).toBe(true);
  await expect(page.getByText('Transaction updated.', { exact: true })).toBeVisible();
}

export async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeEnabled();
  for (let press = 0; press < 40; press += 1) {
    if (await target.evaluate((element) => element.matches(':focus'))) return;
    await page.keyboard.press('Tab');
  }
  await expect(target).toBeFocused();
}

export function spendingInCents(entries: Entry[]) {
  return entries.filter((entry) => entry.type === 'expense').reduce((sum, entry) =>
    sum + BigInt(entry.amount.replace('.', '')), 0n);
}
