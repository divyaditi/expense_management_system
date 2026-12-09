import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type { APIResponse, Page, Response } from '@playwright/test';
import { test, expect, settings, feature, records, reset, setMail, emailOf, signIn, submitInvite, linkFor,
  redeem, passwords, heading, button, staffRow, rowStatus, revokeButton, confirmRevoke, inviteDialog, revokeDialog,
  keyboardReach, invitations, captured, listStaff, identityOrigin } from '../../support/identity';

const fac = 'FAC-004';
const fixture = records(fac);
const owner = fixture['account-owner'];
const active = fixture['account-active-staff'];
const invitee = fixture['new-invitee'];
const accepted = fixture['mail-accepted'].test_harness;
const failed = fixture['mail-failed'].test_harness;
const acceptanceNotice = 'Invitation created. The email provider accepted the message for sending. Inbox delivery is not confirmed.';

test.use(settings);

async function checkInvitation(page: Page, response: APIResponse | Response, delivery: typeof accepted) {
  expect(response.status()).toBe(201);
  const listing = await page.request.get(listStaff);
  expect(listing.status()).toBe(200);
  const pendingAccount = (await listing.json()).find((row: { email: string }) => row.email === emailOf(invitee));
  expect(pendingAccount).toMatchObject({ id: expect.any(String), status: delivery.partial_response_body.status });
  expect(await response.json()).toEqual({ id: pendingAccount.id, ...delivery.partial_response_body });
}

test('The owner can see a staff member move through the access states', { tag: [feature, '@FAC-004'] }, async ({ page, peer, request }) => {
  const row = staffRow(page, emailOf(invitee));
  await test.step('Given the owner has sent an invitation', async () => {
    await reset(request, fac);
    await setMail(request, accepted.provider_http_status);
    await signIn(page, owner);
    await page.goto('/staff');
    expect((await submitInvite(page, emailOf(invitee))).status()).toBe(201);
    await page.goto('/');
  });
  await test.step('When the owner opens Staff Access', async () => {
    await page.getByRole('link', { name: 'Staff access' }).click();
  });
  await test.step('Then the invited staff member is shown as pending', async () => {
    await expect(rowStatus(row, 'Pending')).toBeVisible();
  });
  await test.step('When the recipient accepts the invitation and the owner refreshes Staff Access', async () => {
    const recipient = await peer();
    await redeem(recipient, await linkFor(request, emailOf(invitee)), passwords[invitee.test_harness.new_password_ref], invitee.test_harness.name);
    await expect(heading(recipient, 'Sign in')).toBeVisible();
    await button(page, 'Refresh staff list').click();
  });
  await test.step('Then the staff member is shown as active', async () => {
    await expect(rowStatus(row, 'Active')).toBeVisible();
  });
  await test.step('When the owner revokes access and the change completes', async () => {
    await confirmRevoke(page, emailOf(invitee));
  });
  await test.step('Then the staff member is shown as revoked and the revoke action is no longer available for that account', async () => {
    await expect(rowStatus(row, 'Revoked')).toBeVisible();
    await expect(revokeButton(page, emailOf(invitee))).toHaveCount(0);
  });
});

test('Keyboard users can invite staff and cancel or confirm revocation', { tag: [feature, '@FAC-004'] }, async ({ page, request }) => {
  const opener = button(page, 'Invite staff');
  const dialog = inviteDialog(page);
  const email = dialog.getByLabel('Email', { exact: true });
  const trigger = revokeButton(page, emailOf(active));
  const confirmation = revokeDialog(page);
  const cancel = button(confirmation, 'Cancel');
  const confirm = button(confirmation, 'Revoke access');
  let response: Promise<Response>;
  let invitationRequests = 0;
  await test.step('Given the owner is using only the keyboard on Staff Access', async () => {
    await reset(request, fac);
    await page.goto('/sign-in');
    await expect(page.getByLabel('Email', { exact: true })).toBeFocused();
    await page.keyboard.insertText(emailOf(owner));
    await page.keyboard.press('Tab');
    await expect(page.getByLabel('Password', { exact: true })).toBeFocused();
    await page.keyboard.insertText(passwords[owner.test_harness.password_ref]);
    await page.keyboard.press('Enter');
    await expect(heading(page, 'Overview')).toBeVisible();
    await keyboardReach(page, page.getByRole('link', { name: 'Staff access' }));
    await page.keyboard.press('Enter');
    await expect(heading(page, 'Staff access')).toBeVisible();
  });
  await test.step('When the owner opens the invitation form', async () => {
    await keyboardReach(page, opener);
    await page.keyboard.press('Enter');
  });
  await test.step('Then focus moves to the email field and stays inside the dialog while it is open', async () => {
    await expect(email).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(button(dialog, 'Cancel')).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(button(dialog, 'Send invitation')).toBeFocused();
    await page.keyboard.press('Tab');
    await expect.poll(() => dialog.evaluate(element => element.contains(document.activeElement))).toBe(true);
    await keyboardReach(page, email);
  });
  await test.step('When the owner submits an invalid email', async () => {
    await page.keyboard.insertText(emailOf(fixture['invalid-invite-address']));
    await page.keyboard.press('Enter');
  });
  await test.step('Then the error identifies the field and focus returns to it for correction', async () => {
    await expect(email).toHaveAttribute('aria-invalid', 'true');
    await expect(email).toHaveAccessibleDescription('Enter a valid email address.');
    await expect(email).toBeFocused();
  });
  await test.step('When the owner corrects the email and submits while the mail response is held', async () => {
    await setMail(request, accepted.provider_http_status, true);
    page.on('request', outgoing => { if (new URL(outgoing.url()).pathname === invitations && outgoing.method() === 'POST') invitationRequests += 1; });
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.insertText(emailOf(invitee));
    await keyboardReach(page, button(dialog, 'Send invitation'));
    response = page.waitForResponse(result => new URL(result.url()).pathname === invitations && result.request().method() === 'POST');
    await page.keyboard.press('Enter');
  });
  await test.step('Then the form shows that it is sending and prevents another submission', async () => {
    await expect(button(dialog, 'Sending…')).toBeVisible();
    await expect(button(dialog, 'Sending…')).toBeDisabled();
    await page.keyboard.press('Enter');
    await expect.poll(async () => (await captured(request)).length).toBe(1);
    expect(invitationRequests).toBe(1);
  });
  await test.step('When the response is released and the dialog closes', async () => {
    await setMail(request, accepted.provider_http_status);
    await checkInvitation(page, await response, accepted);
    await expect(dialog).toBeHidden();
  });
  await test.step('Then focus returns to the invitation control and the outcome is announced', async () => {
    await expect(opener).toBeFocused();
    await expect(page.getByRole('status').filter({ hasText: acceptanceNotice })).toBeVisible();
    expect(invitationRequests).toBe(1);
  });
  await test.step('When the owner opens the revocation confirmation with the keyboard', async () => {
    await keyboardReach(page, trigger);
    await page.keyboard.press('Enter');
  });
  await test.step('Then focus starts on Cancel and the dialog actions are reachable without tabbing into the page behind it', async () => {
    await expect(cancel).toBeFocused();
    await page.keyboard.press('Shift+Tab');
    await expect(confirm).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(cancel).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(confirm).toBeFocused();
  });
  await test.step('When the owner presses Escape', async () => {
    await page.keyboard.press('Escape');
  });
  await test.step('Then no access changes and focus returns to the revoke control', async () => {
    await expect(confirmation).toBeHidden();
    await expect(trigger).toBeFocused();
    const listing = await page.request.get(listStaff);
    expect(listing.status()).toBe(200);
    expect(await listing.json()).toContainEqual(active.account);
    await expect(rowStatus(staffRow(page, emailOf(active)), 'Active')).toBeVisible();
  });
  await test.step('When the owner reopens the confirmation and confirms revocation', async () => {
    await page.keyboard.press('Enter');
    await expect(cancel).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(confirm).toBeFocused();
    await page.keyboard.press('Enter');
  });
  await test.step('Then the outcome is announced and focus moves to the invitation control when the revoke control is removed', async () => {
    await expect(page.getByRole('status').filter({ hasText: 'Staff access revoked.' })).toBeVisible();
    await expect(rowStatus(staffRow(page, emailOf(active)), 'Revoked')).toBeVisible();
    await expect(trigger).toHaveCount(0);
    await expect(opener).toBeFocused();
  });
});

test('Mail submission failure is actionable without exposing secrets', { tag: [feature, '@FAC-004'] }, async ({ page, request }) => {
  let response: Response;
  await test.step('Given the owner is inviting staff and a controlled mail service refuses the submission', async () => {
    await reset(request, fac);
    await setMail(request, failed.provider_http_status);
    await signIn(page, owner);
    await page.goto('/staff');
  });
  await test.step('When the invitation request completes', async () => {
    response = await submitInvite(page, emailOf(invitee));
  });
  await test.step('Then the owner is told the invitation exists but the message was not accepted for sending', async () => {
    await checkInvitation(page, response, failed);
    await expect(page.getByRole('alert')).toHaveText('Invitation created, but the email provider did not accept the message.');
  });
  await test.step('And the owner can check the pending account in Staff Access without seeing a private link or provider secret', async () => {
    await button(page, 'Refresh staff list').click();
    await expect(rowStatus(staffRow(page, emailOf(invitee)), 'Pending')).toBeVisible();
    const link = new URL(await linkFor(request, emailOf(invitee)));
    const secret = new URLSearchParams(link.hash.slice(1)).get('credential');
    const rendered = await page.content();
    expect(Boolean(secret && rendered.includes(secret)), 'private invitation credential is not rendered').toBe(false);
    expect(/#credential=|Bearer\s|api[_-]?key/i.test(rendered), 'no credential or provider authorization is rendered').toBe(false);
  });
  await test.step('And the workspace does not automatically send another invitation or claim that mail was delivered', async () => {
    expect((await captured(request)).length).toBe(failed.expected_submission_count);
    await expect(page.getByRole('alert')).not.toContainText(/delivered|accepted for sending/i);
  });
});

test('Mail submission acceptance is not an inbox delivery guarantee', { tag: [feature, '@FAC-004'] }, async ({ page, request }) => {
  let response: Response;
  await test.step('Given a controlled mail service accepts a submission without delivering mail to an inbox', async () => {
    await reset(request, fac);
    await setMail(request, accepted.provider_http_status);
    expect(accepted.deliver_to_inbox).toBe(false);
    await signIn(page, owner);
    await page.goto('/staff');
  });
  await test.step('When the owner sends an invitation', async () => {
    response = await submitInvite(page, emailOf(invitee));
  });
  await test.step('Then the workspace reports acceptance for sending and makes clear that inbox delivery is not confirmed', async () => {
    await checkInvitation(page, response, accepted);
    expect((await captured(request)).length).toBe(1);
    await expect(page.getByRole('status').filter({ hasText: acceptanceNotice })).toHaveText(acceptanceNotice);
  });
});

test('Confirm onboarding and recovery with the approved mail service before release', { tag: [feature, '@FAC-004'] }, async () => {
  const gate = fixture['provider-release-gate'].test_harness;
  const artifact = resolve(__dirname, '../../.tmp/identity-provider-release-evidence.json');
  let evidence: { environment: string; approvals: string[]; provider: string; reviewer: string; review_reference: string;
    fake_provider: boolean; flows: Record<string, string[]>; sanitized: boolean };
  await test.step('Given isolated staging with an approved owner provisioning and recovery policy, a verified sender, and a controlled mailbox', async () => {
    expect(existsSync(artifact), 'Release gate blocked: supply the sanitized evidence from the approved staging and controlled mailbox review').toBe(true);
    evidence = JSON.parse(readFileSync(artifact, 'utf8'));
    expect(evidence.environment).toBe(gate.environment);
    expect(gate.requires.every((approval: string) => evidence.approvals?.includes(approval))).toBe(true);
  });
  await test.step('When the reviewer exercises invitation and recovery using the approved mail service and observes the mailbox and delivery diagnostics', async () => {
    expect(Boolean(evidence.reviewer?.trim() && evidence.provider?.trim() && evidence.review_reference?.trim())).toBe(true);
  });
  await test.step('Then the evidence distinguishes submission acceptance, actual receipt, and failure handling without exposing secrets', async () => {
    for (const flow of ['invitation', 'recovery']) {
      expect(gate.required_observations.every((observation: string) => evidence.flows?.[flow]?.includes(observation)), `${flow} review observations`).toBe(true);
    }
    expect(evidence.sanitized).toBe(true);
  });
  await test.step('And a fake mail response or missing policy approval is not evidence that the release gate passed', async () => {
    expect(evidence.fake_provider).toBe(false);
    expect(gate.requires.every((approval: string) => evidence.approvals?.includes(approval))).toBe(true);
  });
});
