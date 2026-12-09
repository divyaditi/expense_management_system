import type { APIResponse, Page, Response } from '@playwright/test';
import { test, expect, settings, feature, records, reset, emailOf, passwords, credentials, control, redeem,
  heading, signIn, submitSignIn, denied, session, setMail, captured, recovery, button, identityOrigin,
  cookieAndCsrf, submitInvite } from '../../support/identity';

const fac = 'FAC-003';
const fixture = records(fac);
const pending = fixture['account-pending-staff'];
const expired = fixture['account-expired-invitation'];
const staff = fixture['account-active-staff'];
const invitation = fixture['invitation-pending'].test_harness;
const pendingReset = fixture['reset-pending'].test_harness;
const invitationLink = `/accept-invitation#credential=${credentials[invitation.credential_ref]}`;
const invitationPassword = passwords[invitation.new_password_ref];
const mailStatus = fixture['mail-accepted'].test_harness.provider_http_status;

test.use(settings);

test('Only the intended invitation can activate an account, and only once', { tag: [feature, '@FAC-003'] }, async ({ page, peer, request }) => {
  const rejectionCases: APIResponse[] = [];
  const accountState = (record: any) => control(request, 'evidence', { email: emailOf(record) });
  const pendingState = { status: 'pending', has_password: false };
  let replay: Page;
  await test.step('Given an unexpired invitation for a pending staff member and a separate expired invitation', async () => {
    await reset(request, fac);
    expect(await accountState(pending)).toEqual(pendingState);
    expect(await accountState(expired)).toEqual(pendingState);
  });
  await test.step('When someone submits a missing or altered link, a link meant for password recovery, or the expired invitation', async () => {
    for (const credential of [undefined, credentials.altered_invitation, credentials[pendingReset.credential_ref], credentials[fixture['invitation-expired'].test_harness.credential_ref]]) {
      rejectionCases.push(await request.post('/api/v1/auth/accept-invitation', {
        headers: { Origin: identityOrigin }, data: { credential, name: invitation.acceptance_name, new_password: invitationPassword },
      }));
    }
  });
  await test.step('Then neither pending account is activated and neither password is changed', async () => {
    expect(rejectionCases.map(response => response.status())).toEqual([422, 422, 422, 422]);
    expect(await accountState(pending)).toEqual(pendingState);
    expect(await accountState(expired)).toEqual(pendingState);
  });
  await test.step('When the intended recipient sets their password using the unexpired invitation', async () => {
    await redeem(page, invitationLink, invitationPassword, invitation.acceptance_name);
    await expect(heading(page, 'Sign in')).toBeVisible();
  });
  await test.step('Then only the account attached to that invitation becomes active', async () => {
    expect(await accountState(pending)).toEqual({ status: 'active', has_password: true });
    expect(await accountState(expired)).toEqual(pendingState);
    expect(await accountState(staff)).toEqual({ status: 'active', has_password: true });
  });
  await test.step('When someone reopens the used invitation and submits a different password', async () => {
    replay = await peer();
    await redeem(replay, invitationLink, passwords.new_staff, invitation.acceptance_name);
  });
  await test.step('Then the link is rejected and the staff member can still sign in with the originally chosen password', async () => {
    await expect(replay.getByRole('alert')).toContainText('This invitation link is invalid, expired, or already used.');
    await submitSignIn(page, emailOf(pending), invitationPassword);
    await expect(heading(page, 'Overview')).toBeVisible();
  });
});

test('Password recovery does not reveal whether an address is registered', { tag: [feature, '@FAC-003'] }, async ({ page, peer, request }) => {
  test.setTimeout(60_000);
  const acknowledgement = fixture['recovery-acknowledgement'];
  const { registered_address_ref, unregistered_address_ref, expected_http_status, timing_evidence_requires } = acknowledgement.test_harness;
  const attempts: { page: Page; response: Promise<{ response: Response; elapsedMs: number }>; attemptsSent: () => number }[] = [];
  const timings: number[] = [];
  await test.step('Given an isolated recovery environment with a fixed database and mail response budget', async () => {
    await reset(request, fac, { omit_pending_reset: true });
  });
  await test.step('And the mail service can hold a response while a recovery request is pending', async () => {
    await setMail(request, mailStatus, true);
  });
  await test.step('When a keyboard user requests recovery for a registered address and for an unregistered address in separate attempts', async () => {
    for (const [attemptPage, ref] of [[page, registered_address_ref], [await peer(), unregistered_address_ref]] as [Page, string][]) {
      await attemptPage.goto('/request-reset');
      await expect(attemptPage.getByLabel('Email', { exact: true })).toBeFocused();
      await attemptPage.keyboard.insertText(emailOf(fixture[ref]));
      await attemptPage.keyboard.press('Tab');
      await expect(button(attemptPage, 'Request reset link')).toBeFocused();
      let sent = 0;
      attemptPage.on('request', outgoing => { if (new URL(outgoing.url()).pathname === recovery && outgoing.method() === 'POST') sent += 1; });
      const start = performance.now();
      const response = attemptPage.waitForResponse(result => new URL(result.url()).pathname === recovery && result.request().method() === 'POST')
        .then(result => ({ response: result, elapsedMs: performance.now() - start }));
      await attemptPage.keyboard.press('Enter');
      attempts.push({ page: attemptPage, response, attemptsSent: () => sent });
    }
  });
  await test.step('Then each submission shows progress and prevents duplicate submission while pending', async () => {
    try {
      for (const attempt of attempts) {
        const submitting = button(attempt.page, 'Submitting…');
        await expect(submitting).toBeVisible();
        await expect(submitting).toBeDisabled();
        await attempt.page.keyboard.press('Enter');
        expect(attempt.attemptsSent()).toBe(1);
      }
      await expect.poll(async () => (await captured(request)).map(message => message.to)).toEqual([emailOf(fixture[registered_address_ref])]);
    } finally {
      await setMail(request, mailStatus);
    }
  });
  await test.step('And both attempts give the same acknowledgement and move focus to it without revealing account or delivery state', async () => {
    for (const attempt of attempts) {
      const { response, elapsedMs } = await attempt.response;
      timings.push(elapsedMs);
      expect(response.status()).toBe(expected_http_status);
      expect(await response.json()).toEqual(acknowledgement.response_body);
      const status = attempt.page.getByRole('status');
      await expect(status).toHaveText(acknowledgement.response_body.message);
      await expect(status).toBeFocused();
      await expect(attempt.page.getByRole('alert')).toHaveCount(0);
      expect(attempt.attemptsSent()).toBe(1);
    }
  });
  await test.step('And any claim that timing cannot distinguish the addresses requires measurements under approved conditions', async () => {
    const evidence = { registeredMs: timings[0], unregisteredMs: timings[1], claim: 'not evaluated', required: timing_evidence_requires };
    expect(timings).toHaveLength(2);
    for (const elapsed of timings) expect(elapsed).toBeGreaterThan(0);
    await test.info().attach('recovery timing observations (not an indistinguishability assessment)', {
      body: JSON.stringify(evidence), contentType: 'application/json',
    });
  });
});

test('A password change invalidates every older session', { tag: [feature, '@FAC-003'] }, async ({ page, peer, request }) => {
  let second: Page;
  let redemption: Page;
  let oldCredentials: Awaited<ReturnType<typeof cookieAndCsrf>>[];
  let fresh: Page;
  let newCredential: Awaited<ReturnType<typeof cookieAndCsrf>>;
  const resetLink = `/reset#credential=${credentials[pendingReset.credential_ref]}`;
  const resetPassword = passwords[pendingReset.new_password_ref];
  await test.step('Given a staff member is signed in on two browsers and has an unexpired recovery link', async () => {
    await reset(request, fac);
    second = await peer();
    await signIn(page, staff);
    await signIn(second, staff);
    oldCredentials = await Promise.all([page, second].map(cookieAndCsrf));
    expect(oldCredentials[0].Cookie === oldCredentials[1].Cookie).toBe(false);
  });
  await test.step('When the staff member sets a new password using that link in a separate browser', async () => {
    redemption = await peer();
    await redeem(redemption, resetLink, resetPassword);
    await expect(redemption.getByRole('status')).toHaveText('Password updated. Sign in with your new password.');
  });
  await test.step('Then the next protected request from each older session is denied', async () => {
    for (const [index, actor] of [page, second].entries()) await denied(await actor.request.get(session, { headers: oldCredentials[index] }), 401);
  });
  await test.step('And the old password no longer signs in while the new password does', async () => {
    await submitSignIn(redemption, emailOf(staff), passwords[staff.test_harness.password_ref]);
    await expect(redemption.getByRole('alert')).toHaveText('Email or password is incorrect.');
    await denied(await redemption.request.get(session), 401);
    fresh = redemption;
    await submitSignIn(fresh, emailOf(staff), resetPassword);
    await expect(heading(fresh, 'Overview')).toBeVisible();
    newCredential = await cookieAndCsrf(fresh);
  });
  const rejections: Page[] = [];
  await test.step('When someone submits the same recovery link again or submits an expired recovery link', async () => {
    const expiredRef = fixture['reset-expired'].test_harness.credential_ref;
    for (const link of [resetLink, `/reset#credential=${credentials[expiredRef]}`]) {
      const actor = await peer();
      await redeem(actor, link, passwords.incorrect);
      rejections.push(actor);
    }
  });
  await test.step('Then the current password and the new session are unchanged', async () => {
    for (const actor of rejections) await expect(actor.getByRole('alert')).toContainText('This reset link is invalid, expired, or already used.');
    const current = await fresh.request.get(session, { headers: newCredential });
    expect(current.status()).toBe(200);
    expect((await current.json()).account.id).toBe(staff.account.id);
    const another = await peer();
    await another.goto('/sign-in');
    await submitSignIn(another, emailOf(staff), resetPassword);
    await expect(heading(another, 'Overview')).toBeVisible();
  });
});

test('Stored credentials cannot be read back as passwords or links', { tag: [feature, '@FAC-003'] }, async ({ page, peer, request }) => {
  const onboarding = records('FAC-001');
  let evidence: Record<string, boolean>;
  await test.step('Given a disposable database with synthetic accounts and an authorized read-only storage inspection', async () => {
    await reset(request, fac, { provision_owner: true, omit_pending_reset: true });
  });
  await test.step('When a staff member sets a password and the workspace issues invitation and recovery links', async () => {
    await redeem(page, invitationLink, invitationPassword, invitation.acceptance_name);
    await expect(heading(page, 'Sign in')).toBeVisible();
    const owner = await peer();
    await signIn(owner, onboarding['account-owner']);
    await owner.goto(onboarding['direct-denials'].test_harness.staff_page);
    expect((await submitInvite(owner, emailOf(onboarding['new-invitee']))).status()).toBe(201);
    const response = await request.post(recovery, { data: { email: emailOf(staff) }, headers: { Origin: identityOrigin } });
    expect(response.status()).toBe(fixture['recovery-acknowledgement'].test_harness.expected_http_status);
  });
  await test.step('Then the stored password is a salted adaptive hash and link records contain verifiers rather than raw link credentials', async () => {
    evidence = await control(request, 'evidence', { email: emailOf(pending), password_ref: invitation.new_password_ref });
    expect(evidence).toEqual({ salted_adaptive_password: true, invitation_verifier: true, recovery_verifier: true, no_plaintext_links: true });
  });
  await test.step('And the inspection records only pass or fail evidence without copying secrets into the report', async () => {
    expect(Object.values(evidence).every(result => typeof result === 'boolean')).toBe(true);
    await test.info().attach('storage inspection result', { body: JSON.stringify({ passed: Object.values(evidence).every(Boolean) }), contentType: 'application/json' });
  });
});
