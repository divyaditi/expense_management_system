import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { test as base, expect, type APIRequestContext, type APIResponse, type Locator, type Page } from '@playwright/test';
import { identityOrigin } from './identity-origin';

const seed = JSON.parse(readFileSync(resolve(__dirname, '../fixtures/feat-001-account-and-admin-management.seed.json'), 'utf8'));
export const { test_only_passwords: passwords, test_only_link_credentials: credentials, clock } = seed.test_harness;
export const session = '/api/v1/auth/session';
export const listStaff = '/api/v1/admin/staff';
export const invitations = '/api/v1/admin/invitations';
export const recovery = '/api/v1/auth/request-reset';
export const feature = '@FEAT-001';

export function records(fac: string) {
  return Object.fromEntries(seed.scenarios[fac].map((ref: string) => [ref, seed.fixture_records[ref]]));
}

export async function control(request: APIRequestContext, path: string, params: Record<string, string | number | boolean> = {}, method = 'GET') {
  const response = await request.fetch(`/__identity_e2e/${path}`, { method, params });
  expect(response.status(), `identity harness: ${path}`).toBe(200);
  return response.json();
}

export const reset = (request: APIRequestContext, fac: string, options: { provision_owner?: boolean; omit_pending_reset?: boolean } = {}) => control(request, 'seed', { fac, ...options }, 'POST');
export const setClock = (request: APIRequestContext, at: string) => control(request, 'clock', { at }, 'POST');
export const setMail = (request: APIRequestContext, status: number, hold = false) => control(request, 'mail', { status, hold }, 'POST');

type CapturedMail = { to: string; template: string; link: string };
export const captured = (request: APIRequestContext): Promise<CapturedMail[]> => control(request, 'mail');
export async function linkFor(request: APIRequestContext, to: string, template = 'invitation') {
  const matches = (await captured(request)).filter(message => message.to === to && message.template === template);
  expect(matches.length).toBe(1);
  return matches[0].link;
}

export const test = base.extend<{ peer: () => Promise<Page> }>({
  peer: async ({ browser }, use) => {
    const contexts: Awaited<ReturnType<typeof browser.newContext>>[] = [];
    try {
      await use(async () => {
        const context = await browser.newContext({ baseURL: identityOrigin, ignoreHTTPSErrors: true });
        contexts.push(context);
        return context.newPage();
      });
    } finally {
      await Promise.all(contexts.map(context => context.close()));
    }
  },
});
export { expect, identityOrigin };
export const settings = { baseURL: identityOrigin, ignoreHTTPSErrors: true };

export const heading = (page: Page, name: string) => page.getByRole('heading', { name, exact: true });
export const button = (scope: Page | Locator, name: string) => scope.getByRole('button', { name, exact: true });
export const staffRow = (page: Page, email: string) => page.getByRole('row').filter({ has: page.getByText(email, { exact: true }) });
export const rowStatus = (row: Locator, status: string) => row.getByRole('cell', { name: status, exact: true });
export const inviteDialog = (page: Page) => page.getByRole('dialog', { name: 'Invite staff' });
export const revokeDialog = (page: Page) => page.getByRole('dialog', { name: 'Revoke staff access?' });
export const revokeButton = (page: Page, email: string) => button(page, `Revoke access for ${email}`);

export function emailOf(record: any): string {
  return record.account?.email ?? record.test_harness?.email ?? record.request_body.email;
}

export async function submitSignIn(page: Page, email: string, password: string) {
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await button(page, 'Sign in').click();
}

export async function signIn(page: Page, account: any) {
  await page.goto('/sign-in');
  await submitSignIn(page, emailOf(account), passwords[account.test_harness.password_ref]);
  await expect(heading(page, 'Overview')).toBeVisible();
}

export async function submitInvite(page: Page, email: string) {
  await button(page, 'Invite staff').click();
  await inviteDialog(page).getByLabel('Email', { exact: true }).fill(email);
  const response = page.waitForResponse(result => new URL(result.url()).pathname === invitations && result.request().method() === 'POST');
  await button(inviteDialog(page), 'Send invitation').click();
  return response;
}

export async function redeem(page: Page, link: string, password: string, name?: string) {
  await page.goto(link);
  if (name !== undefined) await page.getByLabel('Name', { exact: true }).fill(name);
  await page.getByLabel('New password', { exact: true }).fill(password);
  await button(page, name === undefined ? 'Choose a new password' : 'Accept invitation').click();
}

export async function confirmRevoke(page: Page, email: string) {
  await revokeButton(page, email).click();
  await button(revokeDialog(page), 'Revoke access').click();
  await expect(rowStatus(staffRow(page, email), 'Revoked')).toBeVisible();
}

export async function cookieAndCsrf(page: Page) {
  const response = await page.request.get(session);
  expect(response.status()).toBe(200);
  const { csrf_token } = await response.json();
  const cookie = (await page.context().cookies()).find(entry => entry.name === '__Host-expense_session');
  expect(Boolean(cookie && csrf_token), 'issued session cookie and request verification token').toBe(true);
  return { Cookie: `${cookie!.name}=${cookie!.value}`, Origin: identityOrigin, 'X-CSRF-Token': csrf_token as string };
}

type DirectCase = { method: string; path: string; body_ref?: string; expected_http_status: number; actor: string };
export async function runCases(request: APIRequestContext, cases: DirectCase[], fixture: ReturnType<typeof records>, headers = {}) {
  return Promise.all(cases.map(async entry => ({
    expected: entry.expected_http_status,
    response: await request.fetch(entry.path, {
      method: entry.method, headers, data: entry.body_ref ? fixture[entry.body_ref].request_body : undefined,
    }),
  })));
}

export async function denied(response: APIResponse, status: number) {
  expect(response.status()).toBe(status);
  const payload = await response.json();
  const { code, message } = status === 401
    ? { code: 'unauthorized', message: 'Authentication is required.' }
    : { code: 'forbidden', message: 'Access denied.' };
  expect(payload).toEqual({ code, message, request_id: expect.any(String) });
}

export async function keyboardReach(page: Page, target: Locator) {
  for (let remaining = 35; remaining > 0; remaining -= 1) {
    if (await target.evaluate(element => element === document.activeElement)) return;
    await page.keyboard.press('Tab');
  }
  await expect(target).toBeFocused();
}
