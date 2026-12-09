import type { APIResponse, Page } from '@playwright/test';
import { test, expect, settings, feature, records, reset, emailOf, signIn, confirmRevoke, heading,
  session, listStaff, cookieAndCsrf, runCases, denied, control, identityOrigin, rowStatus, staffRow, setClock } from '../../support/identity';

const fac = 'FAC-002';
const fixture = records(fac);
const owner = fixture['account-owner'];
const staff = fixture['account-active-staff'];
const verification = fixture['direct-denials'].test_harness;
const directCases = (actor: string) => verification.cases.filter((entry: { actor: string }) => entry.actor === actor);

test.use(settings);

test('Revocation takes effect on the next protected request', { tag: [feature, '@FAC-002'] }, async ({ page, peer, request }) => {
  let formerStaff: Page;
  let credential: Awaited<ReturnType<typeof cookieAndCsrf>>;
  let attempts: Awaited<ReturnType<typeof runCases>>;
  let revokedState: unknown;
  const account_id = staff.account.id;
  await test.step('Given an active staff member has loaded the workspace and remains signed in separately from the owner', async () => {
    await reset(request, fac);
    formerStaff = await peer();
    await signIn(formerStaff, staff);
    credential = await cookieAndCsrf(formerStaff);
    await signIn(page, owner);
    await page.goto(verification.staff_page);
  });
  await test.step('When the owner confirms revocation and the change completes', async () => {
    await confirmRevoke(page, emailOf(staff));
    revokedState = await control(request, 'sessions', { account_id });
  });
  await test.step('And the former staff member makes a protected read and a protected change from that same session', async () => {
    attempts = await runCases(formerStaff.request, directCases('revoked_staff'), fixture, credential);
  });
  await test.step('Then both requests are denied without revealing protected information or making a further change', async () => {
    expect(attempts).toHaveLength(2);
    for (const attempt of attempts) await denied(attempt.response, attempt.expected);
    expect(revokedState).toEqual({ total: 1, invalidated: 1 });
    expect(await control(request, 'sessions', { account_id })).toEqual(revokedState);
  });
  await test.step('And the former staff member is returned to sign-in when the workspace next checks access', async () => {
    await formerStaff.reload();
    await expect(heading(formerStaff, 'Sign in')).toBeVisible();
    await expect(heading(formerStaff, 'Overview')).toHaveCount(0);
  });
  await test.step('And the owner remains signed in and sees the staff account as revoked', async () => {
    await page.reload();
    await expect(rowStatus(staffRow(page, emailOf(staff)), 'Revoked')).toBeVisible();
    const activeOwner = await page.request.get(session);
    expect(activeOwner.status()).toBe(200);
    expect((await activeOwner.json()).account).toEqual(owner.account);
  });
});

test('Missing, expired, and unverified requests do not expose or change data', { tag: [feature, '@FAC-002'] }, async ({ page, peer, request }) => {
  const expiry = verification.expired_owner;
  const pending = fixture[verification.owner_without_csrf.unchanged_staff_record_ref].account;
  let original: unknown;
  let credential: Awaited<ReturnType<typeof cookieAndCsrf>>;
  let beforeExpiry: APIResponse;
  let attempts: Awaited<ReturnType<typeof runCases>>;
  let deniedMutation: APIResponse;
  await test.step('Given an isolated workspace with an active owner, staff records, and a controlled session clock', async () => {
    await reset(request, fac);
    await setClock(request, expiry.issue_at);
    original = await control(request, 'staff-record', { account_id: pending.id });
  });
  await test.step('When a visitor without a session requests the staff list and tries to revoke staff directly', async () => {
    attempts = await runCases(request, directCases('guest'), fixture, { Origin: identityOrigin });
  });
  await test.step('Then both requests are denied as unauthenticated without exposing staff details', async () => {
    expect(attempts).toHaveLength(2);
    for (const attempt of attempts) await denied(attempt.response, attempt.expected);
  });
  await test.step('When the owner signs in and requests the staff list just before the session expires', async () => {
    await signIn(page, owner);
    credential = await cookieAndCsrf(page);
    await setClock(request, expiry.pre_expiry_check.at);
    beforeExpiry = await request.get(expiry.pre_expiry_check.path, { headers: credential });
  });
  await test.step('Then the owner can see the staff list', async () => {
    expect(beforeExpiry.status()).toBe(expiry.pre_expiry_check.expected_http_status);
    expect(await beforeExpiry.json()).toContainEqual(original);
  });
  await test.step('When the clock advances past expiry and the owner requests the list and tries to revoke staff with that same session credential', async () => {
    await setClock(request, expiry.denial_checks_at);
    attempts = await runCases(request, directCases('expired_owner'), fixture, credential);
  });
  await test.step('Then both requests are denied as unauthenticated without exposing staff details', async () => {
    expect(attempts).toHaveLength(2);
    for (const attempt of attempts) await denied(attempt.response, attempt.expected);
  });
  let freshOwner: Page;
  await test.step("When the owner signs in again and tries to revoke staff from the workspace's own origin with a valid session but no request verification token", async () => {
    freshOwner = await peer();
    await signIn(freshOwner, owner);
    const before = await freshOwner.request.get(listStaff);
    expect(before.status()).toBe(200);
    expect(await before.json()).toContainEqual(original);
    const [attempt] = await runCases(freshOwner.request, directCases('owner_without_csrf'), fixture, { Origin: identityOrigin });
    deniedMutation = attempt.response;
  });
  await test.step('Then the change is forbidden and a verified read confirms the targeted staff record is unchanged from before the denied requests', async () => {
    await denied(deniedMutation, 403);
    const response = await freshOwner.request.get(listStaff);
    expect(response.status()).toBe(200);
    expect(await response.json()).toContainEqual(original);
  });
});
