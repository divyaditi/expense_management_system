import type { Page } from '@playwright/test';
import { test, expect, settings, feature, records, reset, setMail, emailOf, signIn, submitInvite, linkFor,
  redeem, passwords, heading, button, session, submitSignIn, listStaff, cookieAndCsrf, runCases, denied,
  captured, control, identityOrigin } from '../../support/identity';

const fac = 'FAC-001';
const fixture = records(fac);
const owner = fixture['account-owner'];
const staff = fixture['account-active-staff'];
const invitee = fixture['new-invitee'];
const verification = fixture['direct-denials'].test_harness;
const workspace = fixture['shared-workspace'].test_harness;

test.use(settings);

test('The owner invites a staff member into the shared workspace', { tag: [feature, '@FAC-001'] }, async ({ page, peer, request }) => {
  let recipient: Page;
  const chosenPassword = passwords[invitee.test_harness.new_password_ref];
  await test.step('Given the owner is signed in and the prospective staff member has a separate browser session', async () => {
    await reset(request, fac);
    await signIn(page, owner);
    recipient = await peer();
    expect((await recipient.request.get(session)).status()).toBe(401);
  });
  await test.step('And a controlled mail service captures invitations without sending live mail', async () => {
    await setMail(request, fixture['mail-accepted'].test_harness.provider_http_status);
  });
  await test.step('When the owner invites the prospective staff member by email', async () => {
    await page.goto(verification.staff_page);
    expect((await submitInvite(page, emailOf(invitee))).status()).toBe(201);
  });
  await test.step('And the recipient opens the invitation, enters their name, and chooses their own password', async () => {
    await redeem(recipient, await linkFor(request, emailOf(invitee)), chosenPassword, invitee.test_harness.name);
  });
  await test.step('Then the recipient is prompted to sign in without being signed in automatically', async () => {
    await expect(heading(recipient, 'Sign in')).toBeVisible();
    await expect(recipient.getByRole('status')).toHaveText('Invitation accepted. Sign in with your invited email and new password.');
    await denied(await recipient.request.get(session), 401);
  });
  await test.step('When the recipient signs in with the chosen password', async () => {
    await submitSignIn(recipient, emailOf(invitee), chosenPassword);
    await expect(heading(recipient, 'Overview')).toBeVisible();
  });
  await test.step('Then both people can open and reload the same business workspace in their own sessions', async () => {
    for (const [actor, name] of [[page, owner.account.name], [recipient, invitee.test_harness.name]] as [Page, string][]) {
      await actor.goto(workspace.workspace_path);
      await expect(heading(actor, 'Overview')).toBeVisible();
      await actor.reload();
      await expect(actor).toHaveURL(`${identityOrigin}${workspace.workspace_path}`);
      await expect(heading(actor, 'Overview')).toBeVisible();
      await expect(actor.getByText(`Welcome, ${name}.`, { exact: true })).toBeVisible();
    }
  });
  await test.step('And both roles are eligible for shared business work without granting staff owner privileges', async () => {
    for (const [index, actor] of [page, recipient].entries()) {
      const context = await actor.request.get(workspace.protected_read.path);
      expect(context.status()).toBe(200);
      expect((await context.json()).account.role).toBe(workspace.shared_roles[index]);
      await expect(actor.getByRole('navigation', { name: 'Workspace' }).getByRole('link', { name: 'Overview' })).toBeVisible();
    }
    await expect(page.getByRole('link', { name: 'Staff access' })).toBeVisible();
    await expect(recipient.getByRole('link', { name: 'Staff access' })).toHaveCount(0);
    await denied(await recipient.request.get(listStaff), 403);
  });
});

test('Staff cannot manage other staff', { tag: [feature, '@FAC-001'] }, async ({ page, peer, request }) => {
  let staffPage: Page;
  let original: unknown;
  let attempts: Awaited<ReturnType<typeof runCases>>;
  await test.step('Given an active staff member and the owner are signed in separately', async () => {
    await reset(request, fac);
    staffPage = await peer();
    await signIn(page, owner);
    await signIn(staffPage, staff);
    const response = await page.request.get(listStaff);
    expect(response.status()).toBe(200);
    original = await response.json();
  });
  await test.step('When the staff member opens Staff Access directly and asks the service to list, invite, or revoke staff', async () => {
    await staffPage.goto(verification.staff_page);
    attempts = await runCases(staffPage.request, verification.cases.filter((entry: { actor: string }) => entry.actor === 'staff'), fixture, await cookieAndCsrf(staffPage));
  });
  await test.step('Then the staff member is denied and no staff details are disclosed', async () => {
    await expect(heading(staffPage, 'Access denied')).toBeVisible();
    await expect(staffPage.getByRole('table')).toHaveCount(0);
    await expect(button(staffPage, 'Invite staff')).toHaveCount(0);
    expect(attempts).toHaveLength(3);
    for (const attempt of attempts) await denied(attempt.response, attempt.expected);
  });
  await test.step("And the owner's staff list is unchanged and no invitation is sent", async () => {
    const response = await page.request.get(listStaff);
    expect(response.status()).toBe(200);
    expect(await response.json()).toEqual(original);
    expect((await captured(request)).length).toBe(0);
  });
});

test('Invalid credentials and uninvited visitors do not gain access', { tag: [feature, '@FAC-001'] }, async ({ page, request }) => {
  const unknown = emailOf(fixture['unknown-address']);
  await test.step('Given a signed-out visitor is on the sign-in page', async () => {
    await reset(request, fac);
    await page.goto('/sign-in');
  });
  await test.step("When they submit an existing account's email with the wrong password", async () => {
    await submitSignIn(page, emailOf(staff), passwords.incorrect);
  });
  await test.step('Then sign-in is denied without opening the protected workspace', async () => {
    await expect(page.getByRole('alert')).toHaveText('Email or password is incorrect.');
    await expect(heading(page, 'Overview')).toHaveCount(0);
    await denied(await page.request.get(session), 401);
  });
  await test.step('When they try to sign in with an uninvited email and attempt to set up an account without an invitation', async () => {
    await submitSignIn(page, unknown, passwords.invited_staff);
    await expect(page.getByRole('alert')).toHaveText('Email or password is incorrect.');
    await page.goto('/accept-invitation');
    await expect(page.getByRole('alert')).toContainText('This invitation link is invalid');
    await expect(button(page, 'Accept invitation')).toHaveCount(0);
  });
  await test.step('Then no account or session is created and a direct request for protected information is denied', async () => {
    expect(await control(request, 'evidence', { email: unknown })).toEqual({ status: null, has_password: false });
    await denied(await page.request.get(session), 401);
    await denied(await page.request.get(listStaff), 401);
  });
});
