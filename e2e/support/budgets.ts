import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { test as base, expect, type BrowserContext, type Locator, type Page } from '@playwright/test';
import { entryRow, openTransaction, tabTo } from './records';
import { budgetsOrigin } from './budgets-origin';

export { entryRow, expect, openTransaction, tabTo };
export const april = '2030-04';
export const may = '2030-05';
export const june = '2030-06';
type Criterion = 'FAC-001' | 'FAC-002' | 'FAC-003';
type Role = 'owner' | 'staff';
type Alert = { id: string; month: string; scope: string; scope_label: string; threshold: number; occurred_at: string };
type MailCounts = { attempts: number; messages: number };
type Request = { amount?: string; transaction_date?: string; category_id?: string; description?: string; type?: string };
type Budget = { scope_label: string; limit: string; used: string };
type RecordData = {
  account: { id: string; name: string }; test_harness: { email: string }; category: { id: string; name: string };
  budgets: Budget[]; budget_request: { limit: string }; transaction_request: Request & { description: string };
  transaction_update: Request; transaction: { id: string; description: string }; notification: Alert;
  request_headers: Record<string, string>;
};
const slug = 'feat-004-budgets-and-alerts';
const seed = JSON.parse(readFileSync(resolve(__dirname, '../fixtures', `${slug}.seed.json`), 'utf8')) as {
  test_harness: { session_refs: string[]; common_record_refs: string[]; controls: {
    mail_observation: { expected_delivery_attempt_delta: number; expected_mailbox_message_delta: number };
    overlapping_expense_writes: { first_actor_ref: string; first_request_ref: string; second_actor_ref: string;
      second_request_ref: string; repeat_in_reverse_order_in_fresh_schema: boolean };
    event_insert_failure: { actor_ref: string; target_ref: string; request_ref: string;
      audit_after_failure: { matching_edit_count: number }; audit_after_retry: { matching_edit_count: number;
        operation: string; before: { amount: string; version: number }; after: { amount: string; version: number } } };
  } };
  fixture_records: Record<string, RecordData>;
  scenarios: Record<Criterion, string[]>;
  scenario_setup: Record<string, { initial_record_refs: string[]; request_refs: string[] }>;
};
const feature = readFileSync(resolve(__dirname, '../features', `${slug}.feature`), 'utf8');
const scenarios = [...feature.matchAll(/^  (@[^\n]+)\n  Scenario: ([^\n]+)\n((?:    [^\n]+\n?)+)/gm)];

type Workspace = {
  control: <Result = any>(path: string, method?: string, params?: Record<string, string>) => Promise<Result>;
  reset: () => Promise<void>;
  signIn: (role: Role) => Promise<Page>;
  record: (ref: string) => RecordData;
  initialAlerts: () => Alert[];
};
type Step = () => Promise<unknown>;
export const controls = seed.test_harness.controls;

export const test = base.extend<{ workspace: Workspace }>({
  workspace: async ({ browser, playwright }, use, info) => {
    const fac = info.tags.find((tag) => tag.startsWith('@FAC-'))!.slice(1) as Criterion;
    const setup = seed.scenario_setup[info.title];
    const approved = [...seed.test_harness.session_refs, ...seed.test_harness.common_record_refs,
      ...setup.initial_record_refs, ...setup.request_refs];
    const record = (ref: string) => {
      if (!approved.includes(ref) || !seed.scenarios[fac].includes(ref)) throw new Error(`Unexpected seed ref: ${ref}`);
      return seed.fixture_records[ref];
    };
    const client = await playwright.request.newContext({ baseURL: budgetsOrigin, ignoreHTTPSErrors: true });
    const contexts: BrowserContext[] = [];
    const pages = new Map<Role, Page>();
    let password: string;
    const control: Workspace['control'] = async (path, method = 'GET', params) => {
      const response = await client.fetch(`/__budgets_e2e/${path}`, { method, params });
      await expect(response).toBeOK();
      return response.json();
    };
    async function reset() {
      pages.clear();
      const clock = info.title.includes('June') || (fac === 'FAC-001' && !info.title.startsWith('Editing'))
        || info.tags.includes('@observed_mail_delivery') ? 'june_start' : 'may_start';
      ({ password } = await control('seed', 'POST', { fac, scenario: info.title, clock }));
    }
    try {
      if (info.tags.some((tag) => ['@controlled_mysql_concurrency', '@controlled_event_failure'].includes(tag))) {
        const { mysql } = await control('capabilities');
        test.skip(!mysql, 'Pending: configure EXPENSE_TEST_MYSQL_URL for the disposable MySQL controls.');
      }
      await reset();
      await use({ control, reset, record, initialAlerts: () => setup.initial_record_refs
        .map((ref) => record(ref).notification).filter(Boolean),
      async signIn(role) {
        const previous = pages.get(role);
        if (previous) return previous;
        const account = record(`${role}-session`);
        const context = await browser.newContext({ baseURL: budgetsOrigin, ignoreHTTPSErrors: true, locale: 'en-US',
          timezoneId: 'UTC', recordVideo: { dir: info.outputPath('videos') } });
        contexts.push(context);
        const page = await context.newPage();
        await page.goto('/sign-in');
        await page.getByLabel('Email', { exact: true }).fill(account.test_harness.email);
        await page.getByLabel('Password', { exact: true }).fill(password);
        await page.getByRole('button', { name: 'Sign in', exact: true }).click();
        await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();
        await expect(page.getByText(`Welcome, ${account.account.name}.`, { exact: true })).toBeVisible();
        pages.set(role, page);
        return page;
      } });
    } finally {
      try {
        await Promise.all(contexts.map(async (context, index) => {
          const videos = context.pages().flatMap((page) => page.video() ?? []);
          await context.close();
          for (const video of videos) {
            await info.attach(`Budget session ${index + 1} video`, { path: await video.path(), contentType: 'video/webm' });
          }
        }));
      } finally {
        await client.dispose();
      }
    }
  },
});

export function scenario(fac: Criterion, title: string, run: (workspace: Workspace, steps: (actions: Step[]) => Promise<void>) => Promise<void>) {
  const approved = scenarios.find((match) => match[2] === title);
  if (!approved) throw new Error(`Scenario not found: ${title}`);
  const tags = approved[1].trim().split(/\s+/);
  if (!tags.includes(`@${fac}`)) throw new Error(`Wrong criterion for ${title}`);
  const names = approved[3].trim().split('\n').map((step) => step.trim());
  return [title, { tag: tags }, async ({ workspace }: { workspace: Workspace }) => {
    test.setTimeout(90_000);
    await run(workspace, async (actions) => {
      expect(actions, `Step count for ${title}`).toHaveLength(names.length);
      for (const [index, action] of actions.entries()) await test.step(names[index], action);
    });
  }] as const;
}

export async function showBudgets(page: Page, month: string) {
  await page.goto('/budgets');
  await expect(page.getByRole('heading', { name: 'Budgets', exact: true })).toBeVisible();
  const selector = page.getByLabel('Reporting month');
  if (await selector.inputValue() !== month) await selector.fill(month);
  await expect(selector).toHaveValue(month);
}

export async function showTransactions(page: Page, month: string) {
  await page.goto('/transactions');
  const selector = page.getByLabel('Reporting month');
  await expect(selector).toBeVisible();
  if (await selector.inputValue() !== month) await selector.fill(month);
  await expect(page.getByRole('heading', { name: `Transactions for ${month}`, exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Add transaction', exact: true })).toBeEnabled();
}

export async function expectBudget(page: Page, scope: string, used: string, limit: string, percent?: string) {
  const row = page.getByRole('listitem').filter({ has: page.getByRole('heading', { name: scope, exact: true }) });
  await expect(row.getByText(`USD ${used} used of USD ${limit}`, { exact: true })).toBeVisible();
  if (percent) await expect(row.getByRole('meter', { name: `${scope} limit usage` })).toHaveAttribute('aria-valuetext', percent);
}

export async function expectBudgets(page: Page, rows: Budget[]) {
  for (const { scope_label, limit, used } of rows) await expectBudget(page, scope_label, used, limit);
  await expect(page.getByRole('region', { name: 'Current usage' }).getByRole('listitem')).toHaveCount(rows.length);
}

export function expectNoLimits(page: Page) {
  return expect(page.getByRole('heading', { name: 'No limits set for this month' })).toBeVisible();
}

export async function emptyJune(page: Page) {
  await showBudgets(page, june);
  await expectNoLimits(page);
  const response = await page.request.get('/api/v1/transactions', { params: { month: june } });
  await expect(response).toBeOK();
  expect((await response.json()).entries.filter(({ type }: { type: string }) => type === 'expense')).toEqual([]);
}

export async function saveLimit(page: Page, scope: string, amount: string, edit = false) {
  await page.getByRole('button', { name: edit ? `Edit limit for ${scope}` : 'Set budget limit', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: edit ? 'Edit limit' : 'Set budget limit', exact: true });
  if (!edit && scope !== 'Whole business') await dialog.getByLabel('Budget scope').selectOption({ label: scope });
  await dialog.getByLabel(/^Limit amount/).fill(amount);
  await dialog.getByRole('button', { name: 'Save limit', exact: true }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText('Budget limit saved.', { exact: true })).toBeVisible();
}

const categoryLabel = (workspace: Workspace, categoryId: string) => {
  const categories = seed.test_harness.common_record_refs.map((ref) => workspace.record(ref).category);
  const category = categories.find(({ id }) => id === categoryId);
  if (!category) throw new Error(`Unknown category ID: ${categoryId}`);
  return category.name;
};

async function fillTransaction(workspace: Workspace, dialog: Locator, request: Request) {
  if (request.type) await dialog.getByLabel('Type', { exact: true }).selectOption(request.type);
  if (request.transaction_date) await dialog.getByLabel('Date', { exact: true }).fill(request.transaction_date);
  if (request.amount) await dialog.getByLabel(/^Amount/).fill(request.amount);
  if (request.category_id) await dialog.getByLabel('Expense category').selectOption({ label: categoryLabel(workspace, request.category_id) });
  if (request.description) await dialog.getByLabel('Description (optional)').fill(request.description);
}

export function confirmAdded(page: Page) {
  return expect(page.getByText('Transaction added.', { exact: true })).toBeVisible();
}

export async function prepareExpense(workspace: Workspace, page: Page, month: string, ref: string) {
  await showTransactions(page, month);
  await page.getByRole('button', { name: 'Add transaction', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Add transaction', exact: true });
  await fillTransaction(workspace, dialog, workspace.record(ref).transaction_request);
  return dialog.getByRole('button', { name: 'Save transaction', exact: true });
}

export async function addExpense(workspace: Workspace, page: Page, month: string, ref: string) {
  const submit = await prepareExpense(workspace, page, month, ref);
  await submit.click();
  await confirmAdded(page);
}

export async function editExpense(workspace: Workspace, page: Page, month: string, description: string, ref: string, success = true) {
  await showTransactions(page, month);
  const dialog = await openTransaction(page, description, 'Edit');
  const request = workspace.record(ref).transaction_update;
  await fillTransaction(workspace, dialog, request);
  await dialog.getByRole('button', { name: 'Save transaction', exact: true }).click();
  if (success) {
    await expect(dialog).toBeHidden();
    const target = request.transaction_date?.slice(0, 7) ?? month;
    await expect(page.getByText(target === month ? 'Transaction updated.' : `Transaction moved to ${target}.`, { exact: true })).toBeVisible();
  }
  return dialog;
}

export async function showAlerts(page: Page) {
  const [response] = await Promise.all([
    page.waitForResponse((candidate) => new URL(candidate.url()).pathname === '/api/v1/notifications'
      && candidate.request().method() === 'GET'),
    page.goto('/alerts'),
  ]);
  expect(response.ok(), 'The fresh notifications request succeeded').toBe(true);
  await expect(page.getByRole('heading', { name: 'Budget alerts', exact: true })).toBeVisible();
  return response.json() as Promise<Alert[]>;
}

export function crossing(...scopes: string[]): [string, number][] {
  return scopes.flatMap((scope) => [[scope, 80], [scope, 100]] as [string, number][]);
}

export async function expectAlerts(page: Page, alerts: Alert[], month: string, expected: [string, number][]) {
  const actual = alerts.filter((alert) => alert.month === month);
  expect(actual.map(({ scope_label, threshold }) => `${scope_label}:${threshold}`).sort())
    .toEqual(expected.map(([scope, threshold]) => `${scope}:${threshold}`).sort());
  if (!alerts.length) await expect(page.getByRole('heading', { name: 'No budget alerts yet' })).toBeVisible();
  const rows = page.getByRole('listitem').filter({ hasText: `Reporting month ${month}` });
  await expect(rows).toHaveCount(expected.length);
  for (const [scope, threshold] of expected) {
    const row = rows.filter({ has: page.getByText(`${scope} · Reporting month ${month}`, { exact: true }) });
    await expect(row.getByRole('heading', { name: threshold === 80 ? 'Warning (80%)' : 'Limit reached (100%)', exact: true })).toBeVisible();
  }
}

export function expectOriginalAlerts(actual: Alert[], originals: Alert[]) {
  const canonical = (alerts: Alert[]) => alerts.map((alert) => ({ ...alert, occurred_at: new Date(alert.occurred_at).toISOString() }))
    .sort((first, second) => first.id.localeCompare(second.id));
  expect(canonical(actual)).toEqual(canonical(originals));
}

export async function verifyMail(workspace: Workspace): Promise<MailCounts> {
  const before = await workspace.control<MailCounts>('mail');
  expect(await workspace.control('mail-control', 'POST')).toEqual({ accepted: true });
  const after = await workspace.control<MailCounts>('mail');
  expect(after).toEqual({ attempts: before.attempts + 1, messages: before.messages + 1 });
  return after;
}

export async function expectMailUnchanged(workspace: Workspace, baseline: MailCounts) {
  const observed = controls.mail_observation;
  expect(await workspace.control('mail')).toEqual({ attempts: baseline.attempts + observed.expected_delivery_attempt_delta,
    messages: baseline.messages + observed.expected_mailbox_message_delta });
}
