import { act, fireEvent, render, screen, within } from '@testing-library/react';
import App from './App.jsx';
import { readBrowserRoute } from './routes.js';

const primitives = jest.requireActual('./components/Primitives.jsx');
const fetchDescriptor = Object.getOwnPropertyDescriptor(globalThis, 'fetch');
const fetchMock = jest.fn();
const staffAccount = { id: 'staff-id', name: 'Finance Staff', role: 'staff' };
const ownerAccount = { id: 'owner-id', name: 'Business Owner', role: 'owner' };
const email = 'staff@example.test';
const credential = 'A'.repeat(43);
const dialog = HTMLDialogElement.prototype;
const originalShowModal = Object.getOwnPropertyDescriptor(dialog, 'showModal');
const originalClose = Object.getOwnPropertyDescriptor(dialog, 'close');

function restoreProperty(target, property, descriptor) {
  if (descriptor) {
    Object.defineProperty(target, property, descriptor);
  } else {
    Reflect.deleteProperty(target, property);
  }
}

function reply(body, status = 200) {
  return {
    ok: status < 400,
    status,
    headers: new Headers({ 'Content-Type': 'application/json' }),
    json: async () => body,
  };
}

function session(account) {
  return reply({ account, csrf_token: 'session-csrf' });
}

function openPage(url, options) {
  window.history.replaceState(null, '', url);
  return render(<App initialRoute={readBrowserRoute()} />, options);
}

beforeEach(() => {
  fetchMock.mockReset();
  globalThis.fetch = (path, options) => (
    path === '/api/v1/transaction-audit/capability' ? Promise.resolve(reply({ can_review: false }))
      : fetchMock(path, options)
  );
  dialog.showModal = function showModal() { this.setAttribute('open', ''); };
  dialog.close = function close() { this.removeAttribute('open'); };
});

afterEach(() => {
  jest.restoreAllMocks();
  restoreProperty(globalThis, 'fetch', fetchDescriptor);
  restoreProperty(dialog, 'showModal', originalShowModal);
  restoreProperty(dialog, 'close', originalClose);
  window.history.replaceState(null, '', '/');
});

/** Run 4d2511bff8734343aefca8b7f910b4a3, TASK-002, AC-002: skip target and theme control. */
test('the signed-in overview exposes a focusable skip target and native theme toggle', async () => {
  fetchMock.mockResolvedValueOnce(session(staffAccount));
  openPage('/');
  await screen.findByRole('heading', { name: 'Overview' });

  const main = screen.getByRole('main');
  const skipLink = screen.getByRole('link', { name: 'Skip to main content' });
  expect(skipLink.getAttribute('href')).toBe(`#${main.id}`);
  main.focus();
  expect(document.activeElement).toBe(main);

  const navigation = screen.getByRole('navigation', { name: 'Workspace' });
  const links = within(navigation).getAllByRole('link');
  expect(links.map((link) => link.getAttribute('href'))).toEqual(['/', '/transactions', '/categories']);
  expect(links[0].getAttribute('aria-current')).toBe('page');

  const toggle = screen.getByRole('button', { name: 'Dark mode', pressed: false });
  fireEvent.click(toggle);
  expect(toggle.getAttribute('aria-pressed')).toBe('true');
  expect(document.documentElement.getAttribute('data-bs-theme')).toBe('dark');
});

test('an unregistered path keeps the signed-in navigation without rendering the overview', async () => {
  fetchMock.mockResolvedValueOnce(session(staffAccount));
  openPage('/unregistered');

  await screen.findByRole('heading', { name: 'Page not found' });
  const navigation = screen.getByRole('navigation', { name: 'Workspace' });
  expect(within(navigation).getByRole('link', { name: 'Overview' }).hasAttribute('aria-current'))
    .toBe(false);
  expect(screen.queryByRole('heading', { name: 'Overview' })).toBeNull();
});

test('a route render failure leaves the workspace available and can be retried', async () => {
  fetchMock.mockResolvedValueOnce(session(staffAccount));
  const failure = new Error('Route render failed');
  const OriginalHeading = primitives.PageHeading;
  let shouldFail = true;
  jest.spyOn(primitives, 'PageHeading').mockImplementation((props) => {
    if (shouldFail) {
      throw failure;
    }
    return <OriginalHeading {...props} />;
  });
  const onCaughtError = jest.fn();
  openPage('/', { onCaughtError });

  expect((await screen.findByRole('alert')).textContent).toContain('Could not display this page');
  expect(onCaughtError).toHaveBeenCalledWith(failure, expect.anything());
  expect(screen.getByRole('navigation', { name: 'Workspace' })).toBeTruthy();

  shouldFail = false;
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(screen.getByRole('heading', { name: 'Overview' })).toBeTruthy();
});

/** Run c0b2b2da8fd34f97a1b5bc72fbdddab2, TASK-003, AC-003: invitees activate, sign in, and cannot open owner tools. */
test('an invitee completes onboarding and gets a staff-only workspace', async () => {
  fetchMock.mockResolvedValueOnce(reply({ minimum_password_length: 16 }))
    .mockResolvedValueOnce(reply({ next_path: '/sign-in' }))
    .mockResolvedValueOnce(session(staffAccount));
  openPage(`/accept-invitation#credential=${credential}`);
  expect(window.location.hash).toBe('');
  await screen.findByText('Use at least 16 characters.');
  const name = screen.getByLabelText('Name');
  expect(document.activeElement).toBe(name);
  fireEvent.change(name, { target: { value: staffAccount.name } });
  fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'synthetic-password' } });
  fireEvent.click(screen.getByRole('button', { name: 'Accept invitation' }));

  await screen.findByRole('heading', { name: 'Sign in' });
  expect(screen.getByRole('status').textContent).toContain('Invitation accepted');
  const [url, init] = fetchMock.mock.calls[1];
  expect(url).toBe('/api/v1/auth/accept-invitation');
  expect(JSON.parse(init.body)).toEqual({
    credential, name: staffAccount.name, new_password: 'synthetic-password',
  });
  expect(window.location.pathname).toBe('/sign-in');
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'synthetic-password' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));

  await screen.findByRole('heading', { name: 'Overview' });
  expect(screen.queryByRole('link', { name: 'Staff access' })).toBeNull();
  act(() => {
    window.history.pushState(null, '', '/staff');
    window.dispatchEvent(new PopStateEvent('popstate'));
  });
  expect(screen.getByRole('heading', { name: 'Access denied' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Invite staff' })).toBeNull();
  expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
    '/api/v1/auth/password-policy', '/api/v1/auth/accept-invitation', '/api/v1/auth/login',
  ]);
});

/** Run c0b2b2da8fd34f97a1b5bc72fbdddab2, TASK-003, AC-003: owners see pending, active and revoked staff plus honest delivery feedback. */
test('owners can invite, see staff status changes, and revoke active access', async () => {
  const staff = { ...staffAccount, email };
  fetchMock.mockResolvedValueOnce(session(ownerAccount))
    .mockResolvedValueOnce(reply([]))
    .mockResolvedValueOnce(reply({ id: staff.id, delivery_status: 'accepted' }, 201))
    .mockResolvedValueOnce(reply([{ ...staff, status: 'pending' }]))
    .mockResolvedValueOnce(reply([{ ...staff, status: 'active' }]))
    .mockResolvedValueOnce(reply(null, 204))
    .mockResolvedValueOnce(reply([{ ...staff, status: 'revoked' }]));
  openPage('/staff');
  await screen.findByRole('heading', { name: 'No staff yet' });
  fireEvent.click(screen.getByRole('button', { name: 'Invite staff' }));
  const invite = within(screen.getByRole('dialog', { name: 'Invite staff' }));
  fireEvent.change(invite.getByLabelText('Email'), { target: { value: email } });
  fireEvent.click(invite.getByRole('button', { name: 'Send invitation' }));

  await screen.findByText('Pending');
  expect(screen.getByRole('status').textContent).toMatch(/accepted.*inbox delivery is not confirmed/i);
  const [path, init] = fetchMock.mock.calls[2];
  expect(path).toBe('/api/v1/admin/invitations');
  expect(init.headers.get('X-CSRF-Token')).toBe('session-csrf');
  expect(JSON.parse(init.body)).toEqual({ email });

  fireEvent.click(screen.getByRole('button', { name: 'Refresh staff list' }));
  await screen.findByText('Active');
  fireEvent.click(screen.getByRole('button', { name: `Revoke access for ${email}` }));
  const confirm = within(screen.getByRole('dialog', { name: 'Revoke staff access?' }));
  expect(confirm.getByText(/signed-in sessions/)).toBeTruthy();
  fireEvent.click(confirm.getByRole('button', { name: 'Revoke access' }));
  await screen.findByText('Revoked');
  expect(screen.queryByRole('button', { name: `Revoke access for ${email}` })).toBeNull();
  expect(fetchMock.mock.calls[5][0]).toBe(`/api/v1/admin/staff/${staff.id}/revoke`);
});

/** Run c0b2b2da8fd34f97a1b5bc72fbdddab2, TASK-003, AC-003: uncertain delivery leaves pending staff and never claims the email was delivered. */
test.each([
  ['failed', /did not accept/], ['ambiguous', /could not confirm/],
])('an invitation with %s delivery shows a warning', async (deliveryStatus, warning) => {
  fetchMock.mockResolvedValueOnce(session(ownerAccount))
    .mockResolvedValueOnce(reply([]))
    .mockResolvedValueOnce(reply({ delivery_status: deliveryStatus }, 201))
    .mockResolvedValueOnce(reply([{ ...staffAccount, email, status: 'pending' }]));
  openPage('/staff');
  await screen.findByRole('heading', { name: 'No staff yet' });
  fireEvent.click(screen.getByRole('button', { name: 'Invite staff' }));
  const invite = within(screen.getByRole('dialog', { name: 'Invite staff' }));
  fireEvent.change(invite.getByLabelText('Email'), { target: { value: email } });
  fireEvent.click(invite.getByRole('button', { name: 'Send invitation' }));

  await screen.findByText('Pending');
  expect(screen.getByRole('alert').textContent).toMatch(warning);
});

/** Run c0b2b2da8fd34f97a1b5bc72fbdddab2, TASK-003, AC-003: expired links show recovery instead of granting access. */
test('an expired invitation cannot enter the workspace', async () => {
  fetchMock.mockResolvedValueOnce(reply({ minimum_password_length: 16 }))
    .mockResolvedValueOnce(reply({}, 422));
  openPage(`/accept-invitation#credential=${credential}`);
  await screen.findByText('Use at least 16 characters.');
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: staffAccount.name } });
  fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'synthetic-password' } });
  fireEvent.click(screen.getByRole('button', { name: 'Accept invitation' }));

  const alert = await screen.findByRole('alert');
  expect(alert.textContent).toMatch(/expired.*ask the owner/i);
  expect(document.activeElement).toBe(alert);
  expect(screen.queryByRole('navigation', { name: 'Workspace' })).toBeNull();
});

/** Run c0b2b2da8fd34f97a1b5bc72fbdddab2, TASK-003, AC-003: a new invitation replaces the in-progress link and form. */
test('a fragment-only invitation navigation resets the form and uses the new credential', async () => {
  fetchMock.mockResolvedValueOnce(reply({ minimum_password_length: 16 }))
    .mockResolvedValueOnce(reply({ minimum_password_length: 16 }))
    .mockResolvedValueOnce(reply({ next_path: '/sign-in' }));
  openPage(`/accept-invitation#credential=${credential}`);
  await screen.findByText('Use at least 16 characters.');
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Previous Invitee' } });

  const replacement = 'B'.repeat(43);
  act(() => {
    window.history.pushState(null, '', `#credential=${replacement}`);
    window.dispatchEvent(new HashChangeEvent('hashchange', { newURL: window.location.href }));
  });
  expect(window.location.hash).toBe('');
  expect(screen.getByLabelText('Name').value).toBe('');
  await screen.findByText('Use at least 16 characters.');
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: staffAccount.name } });
  fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'synthetic-password' } });
  fireEvent.click(screen.getByRole('button', { name: 'Accept invitation' }));

  await screen.findByRole('heading', { name: 'Sign in' });
  expect(JSON.parse(fetchMock.mock.calls[2][1].body).credential).toBe(replacement);
});

/** Run c0b2b2da8fd34f97a1b5bc72fbdddab2, TASK-003, AC-003: password guidance and validation stay separate from link errors. */
test('an invitation password error focuses the password field without a link error', async () => {
  fetchMock.mockResolvedValueOnce(reply({ minimum_password_length: 19 }))
    .mockResolvedValueOnce(reply({
      code: 'password_too_short', message: 'Use at least 20 characters.',
    }, 422));
  openPage(`/accept-invitation#credential=${credential}`);
  await screen.findByText('Use at least 19 characters.');
  const password = screen.getByLabelText('New password');
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: staffAccount.name } });
  fireEvent.change(password, { target: { value: 'short' } });
  fireEvent.click(screen.getByRole('button', { name: 'Accept invitation' }));

  const error = await screen.findByText('Use at least 20 characters.');
  expect(password.getAttribute('aria-describedby').split(' ')).toContain(error.id);
  expect(password.getAttribute('aria-invalid')).toBe('true');
  expect(document.activeElement).toBe(password);
  expect(screen.queryByRole('alert')).toBeNull();
});

test('a cached staff page hides protected content until the session is rechecked', async () => {
  let finish;
  const recheck = new Promise((resolve) => { finish = resolve; });
  fetchMock.mockResolvedValueOnce(session(ownerAccount)).mockResolvedValueOnce(reply([]))
    .mockReturnValueOnce(recheck);
  openPage('/staff');
  await screen.findByRole('heading', { name: 'No staff yet' });

  act(() => window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })));
  expect(screen.queryByRole('navigation', { name: 'Workspace' })).toBeNull();
  expect(screen.getByRole('status').textContent).toMatch(/checking your session/i);
  expect(fetchMock.mock.calls[2][0]).toBe('/api/v1/auth/session');

  await act(async () => finish(reply({}, 401)));
  expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Invite staff' })).toBeNull();
});

/** Run c0b2b2da8fd34f97a1b5bc72fbdddab2, TASK-003, AC-003: a rejected session removes protected staff controls. */
test('session expiry removes the protected workspace', async () => {
  fetchMock.mockResolvedValueOnce(session(ownerAccount)).mockResolvedValueOnce(reply({}, 401));
  openPage('/staff');
  await screen.findByRole('heading', { name: 'Sign in' });
  expect(window.location.pathname).toBe('/sign-in');
  expect(screen.getByRole('status').textContent).toMatch(/session ended/i);
  expect(screen.queryByRole('button', { name: 'Invite staff' })).toBeNull();
});

test('sign-in validates required fields and keeps credential errors generic', async () => {
  fetchMock.mockResolvedValueOnce(reply({ message: 'Private server details' }, 401));
  openPage('/sign-in');
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
  const emailField = screen.getByLabelText('Email');
  expect(document.activeElement).toBe(emailField);
  expect(emailField.getAttribute('aria-invalid')).toBe('true');
  expect(fetchMock).not.toHaveBeenCalled();

  fireEvent.change(emailField, { target: { value: email } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'synthetic-password' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
  const alert = await screen.findByRole('alert');
  expect(alert.textContent).toBe('Email or password is incorrect.');
  expect(document.activeElement).toBe(alert);
});

test('recovery acknowledges requests without revealing account state', async () => {
  fetchMock.mockResolvedValueOnce(reply({}, 202));
  openPage('/request-reset');
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } });
  fireEvent.click(screen.getByRole('button', { name: 'Request reset link' }));
  expect((await screen.findByRole('status')).textContent).toMatch(/if the account is eligible/i);
  expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/auth/request-reset');
});

test('a reset returns to sign-in without opening a workspace', async () => {
  fetchMock.mockResolvedValueOnce(reply({ minimum_password_length: 16 }))
    .mockResolvedValueOnce(reply({ next_path: '/sign-in' }));
  openPage(`/reset#credential=${credential}`);
  await screen.findByText('Use at least 16 characters.');
  fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'synthetic-password' } });
  fireEvent.click(screen.getByRole('button', { name: 'Choose a new password' }));
  const status = await screen.findByRole('status');
  expect(status.textContent).toContain('Password updated');
  expect(window.location.pathname).toBe('/sign-in');
  expect(screen.queryByRole('navigation', { name: 'Workspace' })).toBeNull();
});

test('sign-out clears protected content before the server responds', async () => {
  let finish;
  const logout = new Promise((resolve) => { finish = resolve; });
  fetchMock.mockResolvedValueOnce(session(ownerAccount)).mockReturnValueOnce(logout);
  openPage('/');
  fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }));
  expect(screen.queryByRole('navigation', { name: 'Workspace' })).toBeNull();
  expect(screen.getByRole('status').textContent).toMatch(/signing out/i);
  await act(async () => finish(reply(null, 204)));
  expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy();
  expect(screen.getByRole('status').textContent).toMatch(/signed out/i);
  const [path, init] = fetchMock.mock.calls[1];
  expect(path).toBe('/api/v1/auth/logout');
  expect(init.headers.get('X-CSRF-Token')).toBe('session-csrf');
});
