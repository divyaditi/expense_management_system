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
  return reply({ account, csrf_token: 'session-csrf', reporting_month: '2026-04' });
}

function openPage(url, options) {
  window.history.replaceState(null, '', url);
  return render(<App initialRoute={readBrowserRoute()} />, options);
}

beforeEach(() => {
  fetchMock.mockReset();
  globalThis.fetch = async (path, options) => {
    if (path === '/api/v1/transaction-audit/capability') {
      return reply({ can_review: false });
    }
    if (path === '/api/v1/dashboard/2026-04') {
      return reply({
        month: '2026-04', currency: 'USD', income_total: '0.00', expense_total: '0.00',
        entry_counts: { income: 0, expense: 0 }, week_buckets: [], category_spending: [],
        budget_usage: [],
      });
    }
    return fetchMock(path, options);
  };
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

  await screen.findByText('No transactions this month.');
  const main = screen.getByRole('main');
  const skipLink = screen.getByRole('link', { name: 'Skip to main content' });
  expect(skipLink.getAttribute('href')).toBe(`#${main.id}`);
  main.focus();
  expect(document.activeElement).toBe(main);

  const navigation = screen.getByRole('navigation', { name: 'Workspace' });
  const links = within(navigation).getAllByRole('link');
  expect(links.map((link) => link.getAttribute('href'))).toEqual([
    '/dashboard', '/reports', '/transactions', '/categories', '/budgets', '/alerts',
  ]);
  expect(links[0].getAttribute('aria-current')).toBe('page');

  const toggle = screen.getByRole('button', { name: 'Dark mode', pressed: false });
  fireEvent.click(toggle);
  expect(toggle.getAttribute('aria-pressed')).toBe('true');
  expect(document.documentElement.getAttribute('data-bs-theme')).toBe('dark');
});

/** FEAT-003, TASK-003, AC-003: both roles see shared totals and can correct the selected month. */
test.each([ownerAccount, staffAccount])('$role can review and correct a selected month', async (account) => {
  const month = '2026-03';
  const category = { id: 'travel', name: 'Travel' };
  let record = {
    id: 'fare', transaction_date: `${month}-06`, type: 'expense', amount: '20.00',
    category_id: category.id, description: 'Train fare', version: 1,
  };
  fetchMock.mockImplementation(async (path, options) => {
    if (path === '/api/v1/auth/session') {
      return session(account);
    }
    if (path === '/api/v1/categories') {
      return reply([category]);
    }
    if (path === '/api/v1/transactions/fare' && options.method === 'PATCH') {
      const change = JSON.parse(options.body);
      expect(change).toMatchObject({ expected_version: 1, amount: '15.00' });
      record = { ...record, ...change, version: 2 };
      return reply(record);
    }
    if (path === `/api/v1/transactions?month=${month}`) {
      return reply({ month, currency: 'USD', entries: [record] });
    }
    if (path === `/api/v1/reports/${month}` || path === '/api/v1/reports/2026-04') {
      const selected = path.endsWith(month);
      return reply({
        month: path.split('/').at(-1), currency: 'USD', income_total: '100.00',
        expense_total: selected ? record.amount : '0.00', category_spending: selected
          ? [{ category_id: category.id, label: category.name, amount: record.amount }] : [],
      });
    }
    throw new Error(`Unexpected request: ${path}`);
  });

  openPage('/reports');
  await screen.findByRole('heading', { name: 'No expenses this month' });
  const selector = screen.getByLabelText('Reporting month');
  selector.focus();
  fireEvent.change(selector, { target: { value: month } });
  expect(document.activeElement).toBe(selector);
  const region = await screen.findByRole('region', { name: `Spending by category for ${month}` });
  expect(within(region).getByRole('cell', { name: 'USD 20.00' })).toBeTruthy();
  expect(within(region).getByRole('cell', { name: '100.00%' })).toBeTruthy();
  const transactions = screen.getByRole('link', { name: 'View transactions' });
  expect(transactions.getAttribute('href')).toBe(`/transactions?month=${month}`);
  transactions.focus();
  expect(document.activeElement).toBe(transactions);
  fireEvent.click(transactions);
  expect(window.location.search).toBe(`?month=${month}`);
  expect(document.activeElement).toBe(screen.getByRole('main'));
  expect(screen.getByLabelText('Reporting month').value).toBe(month);

  fireEvent.click(await screen.findByRole('button', { name: 'Edit Train fare' }));
  const modal = await screen.findByRole('dialog');
  await within(modal).findByRole('option', { name: 'Travel' });
  const amount = within(modal).getByLabelText('Amount (USD)');
  fireEvent.change(amount, { target: { value: '15.00' } });
  fireEvent.submit(amount.form);
  await screen.findByText('Transaction updated.');
  fireEvent.click(screen.getByRole('link', { name: 'Reports' }));
  expect(screen.getByLabelText('Reporting month').value).toBe(month);
  expect(await screen.findByRole('cell', { name: 'USD 15.00' })).toBeTruthy();
  expect(screen.queryByRole('cell', { name: 'USD 20.00' })).toBeNull();
});

/** FEAT-003, TASK-003, AC-003: a direct Transactions link opens only a valid selected month. */
test.each([
  ['2026-03', '2026-03'],
  ['2026-13', '2026-04'],
])('a Transactions deep link with month %s loads %s', async (query, month) => {
  fetchMock.mockImplementation(async (path) => {
    if (path === '/api/v1/auth/session') return session(staffAccount);
    if (path === '/api/v1/categories') return reply([]);
    if (path === `/api/v1/transactions?month=${month}`) {
      return reply({ month, currency: 'USD', entries: [] });
    }
    throw new Error(`Unexpected request: ${path}`);
  });

  openPage(`/transactions?month=${query}`);
  await screen.findByRole('heading', { name: 'Transactions' });
  expect(screen.getByLabelText('Reporting month').value).toBe(month);
  await screen.findByRole('heading', { name: 'No transactions this month' });
});

/** FEAT-003, TASK-003, AC-003: report load retry retains keyboard focus through repeat failure. */
test('report retry moves focus to loading and restores it when retry fails', async () => {
  let finishRetry;
  const pendingRetry = new Promise((resolve) => { finishRetry = resolve; });
  fetchMock.mockResolvedValueOnce(session(staffAccount)).mockResolvedValueOnce(reply({}, 503))
    .mockReturnValueOnce(pendingRetry);
  openPage('/reports');

  const retry = await screen.findByRole('button', { name: 'Try again' });
  retry.focus();
  fireEvent.click(retry);
  const loading = screen.getByText('Loading report for 2026-04…');
  expect(document.activeElement.contains(loading)).toBe(true);
  expect(document.activeElement).not.toBe(document.body);
  await act(async () => finishRetry(reply({}, 503)));
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Try again' }));
});

/** FEAT-003, TASK-003, AC-003: reviewing an unconfirmed add focuses Transactions after the modal closes. */
test('reviewing an unconfirmed dashboard add focuses the destination after closing', async () => {
  const targetMonth = '2026-03';
  fetchMock.mockImplementation(async (path, options) => {
    if (path === '/api/v1/auth/session') return session(staffAccount);
    if (path === '/api/v1/categories') return reply([{ id: 'travel', name: 'Travel' }]);
    if (path === '/api/v1/transactions' && options.method === 'POST') return reply({}, 503);
    if (path === `/api/v1/transactions?month=${targetMonth}`) {
      return reply({ month: targetMonth, currency: 'USD', entries: [] });
    }
    throw new Error(`Unexpected request: ${path}`);
  });
  openPage('/dashboard');
  await screen.findByText('No transactions this month.');
  const trigger = screen.getByRole('button', { name: 'Add transaction' });
  trigger.focus();
  fireEvent.click(trigger);
  const modal = screen.getByRole('dialog');
  const fields = within(modal);
  await fields.findByRole('option', { name: 'Travel' });
  fireEvent.change(fields.getByLabelText('Date'), { target: { value: `${targetMonth}-06` } });
  fireEvent.change(fields.getByLabelText('Expense category'), { target: { value: 'travel' } });
  const amount = fields.getByLabelText('Amount (USD)');
  fireEvent.change(amount, { target: { value: '12.50' } });
  fireEvent.submit(amount.form);

  const review = await fields.findByRole('button', { name: 'Review transactions' });
  const main = screen.getByRole('main');
  const originalFocus = main.focus.bind(main);
  const focusMain = jest.spyOn(main, 'focus').mockImplementation(() => {
    expect(modal.open).toBe(false);
    expect(within(main).getByRole('heading', { name: 'Transactions' })).toBeTruthy();
    originalFocus();
  });
  fireEvent.click(review);
  expect(focusMain).toHaveBeenCalledTimes(1);
  expect(document.activeElement).toBe(main);
  expect(screen.getByLabelText('Reporting month').value).toBe(targetMonth);
  await screen.findByRole('heading', { name: 'No transactions this month' });
});

/** FEAT-003, TASK-003, AC-003: the focusable export button retries and pins the initiating month. */
test('staff can retry an export that stays pinned after changing months', async () => {
  const createDescriptor = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
  const revokeDescriptor = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');
  const csv = new Blob(['month\n2026-04\n'], { type: 'text/csv' });
  const createUrl = jest.fn(() => 'blob:report');
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createUrl });
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: jest.fn() });
  const downloads = [];
  jest.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function capture() {
    downloads.push(this.download);
  });
  let finishExport;
  const exportResponse = new Promise((resolve) => { finishExport = resolve; });
  const csvResponses = [Promise.resolve(reply({}, 503)), exportResponse];
  fetchMock.mockImplementation(async (path, options) => {
    if (path === '/api/v1/auth/session') {
      return session(staffAccount);
    }
    if (path.endsWith('/csv')) {
      expect(path).toBe('/api/v1/reports/2026-04/csv');
      expect(options.credentials).toBe('same-origin');
      return csvResponses.shift();
    }
    return reply({ month: path.split('/').at(-1), currency: 'USD', income_total: '0.00',
      expense_total: '0.00', category_spending: [] });
  });
  jest.useFakeTimers();
  try {
    openPage('/reports');
    const exportButton = await screen.findByRole('button', { name: 'Export CSV' });
    exportButton.focus();
    expect(document.activeElement).toBe(exportButton);
    fireEvent.click(exportButton);
    const retry = await screen.findByRole('button', { name: 'Retry CSV export' });
    expect(document.activeElement).toBe(retry);
    fireEvent.click(retry);
    fireEvent.change(screen.getByLabelText('Reporting month'), { target: { value: '2026-05' } });
    await act(async () => finishExport({
      ok: true, headers: new Headers({ 'Content-Type': 'text/csv' }), blob: async () => csv,
    }));
    expect(createUrl).toHaveBeenCalledWith(csv);
    expect(downloads).toEqual(['expense-report-2026-04.csv']);
    expect(screen.getByText('CSV download started for 2026-04.')).toBeTruthy();
  } finally {
    jest.runOnlyPendingTimers();
    jest.useRealTimers();
    restoreProperty(URL, 'createObjectURL', createDescriptor);
    restoreProperty(URL, 'revokeObjectURL', revokeDescriptor);
  }
});

/** Run 8cef49087b21436ca18f807ab9dc21b9, TASK-002, AC-002: both roles see historical alerts after usage falls. */
test.each([ownerAccount, staffAccount])('$role can revisit the same alerts after a correction', async (account) => {
  const month = '2026-05';
  const usage = { month, scope: 'business', scope_label: 'Whole business', currency: 'USD', limit: '100.00' };
  const category = { ...usage, scope: 'category:travel', scope_label: 'Travel', used: '79.99' };
  const events = [
    { ...usage, id: 'warning-event', threshold: 80, occurred_at: '2026-05-08T12:00:00Z' },
    { ...usage, id: 'limit-event', threshold: 100, occurred_at: '2026-05-09T12:00:00Z' },
  ];
  let used = '120.50';
  fetchMock.mockImplementation(async (path) => {
    if (path === '/api/v1/auth/session') {
      return session(account);
    }
    if (path === '/api/v1/notifications') {
      return reply(events);
    }
    if (path === `/api/v1/budgets/${month}`) {
      return reply([category, { ...usage, used }]);
    }
    return reply([]);
  });
  openPage('/budgets');
  await screen.findByRole('heading', { name: 'Budgets' });
  expect(screen.getByLabelText('Reporting month').value).toBe('2026-04');
  const nav = within(screen.getByRole('navigation', { name: 'Workspace' }));
  fireEvent.change(screen.getByLabelText('Reporting month'), { target: { value: month } });
  await screen.findByText('120%');
  const meters = screen.getAllByRole('meter');
  expect(meters.map((meter) => meter.getAttribute('aria-label')))
    .toEqual(['Whole business limit usage', 'Travel limit usage']);
  expect(meters.map((meter) => meter.value)).toEqual([100, 79]);
  expect(screen.getByText('USD 120.50 used of USD 100.00')).toBeTruthy();

  fireEvent.click(nav.getByRole('link', { name: 'Budget alerts' }));
  await screen.findByRole('heading', { name: 'Limit reached (100%)' });
  const history = () => within(screen.getByRole('region', { name: 'Alert history' }));
  const readEvents = () => history().getAllByRole('listitem').map((item) => item.textContent);
  const initialEvents = readEvents();
  expect(initialEvents[0]).toContain('Limit reached (100%)');
  expect(initialEvents[1]).toContain('Warning (80%)');
  expect(initialEvents.every((event) => event.includes(`Whole business · Reporting month ${month}`)))
    .toBe(true);
  expect(nav.getByRole('link', { name: 'Budget alerts' }).getAttribute('aria-current')).toBe('page');

  used = '30.00';
  fireEvent.click(nav.getByRole('link', { name: 'Budgets' }));
  await screen.findByText('USD 30.00 used of USD 100.00');
  expect(screen.getByLabelText('Reporting month').value).toBe(month);
  expect(screen.queryByText('Limit reached')).toBeNull();
  fireEvent.click(nav.getByRole('link', { name: 'Budget alerts' }));
  await screen.findByRole('heading', { name: 'Limit reached (100%)' });
  expect(readEvents()).toEqual(initialEvents);
  expect(fetchMock.mock.calls.filter(([path]) => path === '/api/v1/notifications')).toHaveLength(2);
});

test('setting a limit for an existing scope requires an explicit edit', async () => {
  const month = '2026-05';
  let budget = { month, scope: 'business', scope_label: 'Whole business', currency: 'USD', limit: '100.00', used: '80.00' };
  fetchMock.mockImplementation(async (path, options) => {
    if (path === '/api/v1/auth/session') {
      return session(staffAccount);
    }
    if (path === `/api/v1/budgets/${month}`) {
      return reply([budget]);
    }
    if (path === `/api/v1/budgets/${month}/business` && options.method === 'PUT') {
      budget = { ...budget, ...JSON.parse(options.body) };
      return reply(budget);
    }
    return reply([]);
  });

  openPage('/budgets');
  await screen.findByRole('heading', { name: 'Budgets' });
  fireEvent.change(screen.getByLabelText('Reporting month'), { target: { value: month } });
  await screen.findByText('Near limit');
  fireEvent.click(screen.getByRole('button', { name: 'Set budget limit' }));
  const setDialog = within(screen.getByRole('dialog', { name: 'Set budget limit' }));
  expect(setDialog.getByLabelText('Budget scope').value).toBe('business');
  expect(setDialog.queryByRole('button', { name: 'Save limit' })).toBeNull();
  fireEvent.click(setDialog.getByRole('button', { name: 'Edit limit' }));

  const editDialog = within(screen.getByRole('dialog', { name: 'Edit limit' }));
  expect(editDialog.getByText(`Whole business · Reporting month ${month}`)).toBeTruthy();
  expect(editDialog.queryByLabelText('Budget scope')).toBeNull();
  const amount = editDialog.getByLabelText('Limit amount (USD)');
  expect(amount.value).toBe('100.00');
  fireEvent.change(amount, { target: { value: '0' } });
  fireEvent.click(editDialog.getByRole('button', { name: 'Save limit' }));
  expect(editDialog.getByRole('alert').textContent).toContain('Check the budget limit');
  expect(fetchMock.mock.calls.some(([, options]) => options.method === 'PUT')).toBe(false);

  fireEvent.change(amount, { target: { value: '150.01' } });
  fireEvent.click(editDialog.getByRole('button', { name: 'Save limit' }));
  await screen.findByText('USD 80.00 used of USD 150.01');
  expect(fetchMock).toHaveBeenCalledWith(`/api/v1/budgets/${month}/business`, expect.objectContaining({
    method: 'PUT', body: '{"limit":"150.01"}', credentials: 'same-origin',
  }));
});

test('a new category budget sends the exact decimal limit for the selected month and scope', async () => {
  const month = '2026-05';
  const scope = 'category:travel';
  const scopeUrl = `/api/v1/budgets/${month}/${encodeURIComponent(scope)}`;
  const unused = { month, scope, scope_label: 'Travel', currency: 'USD', limit: null, used: '0.00' };
  let saved;
  fetchMock.mockImplementation(async (path, options) => {
    if (path === '/api/v1/auth/session') {
      return session(ownerAccount);
    }
    if (path === '/api/v1/categories') {
      return reply([{ id: 'travel', name: 'Travel' }]);
    }
    if (path === scopeUrl) {
      if (options.method === 'PUT') {
        saved = { ...unused, ...JSON.parse(options.body) };
      }
      return reply(saved ?? unused);
    }
    return reply(saved && path === `/api/v1/budgets/${month}` ? [saved] : []);
  });

  openPage('/budgets');
  await screen.findByRole('heading', { name: 'Budgets' });
  fireEvent.change(screen.getByLabelText('Reporting month'), { target: { value: month } });
  await screen.findByText('No limits set for this month');
  fireEvent.click(screen.getByRole('button', { name: 'Set budget limit' }));
  const form = within(screen.getByRole('dialog', { name: 'Set budget limit' }));
  await form.findByRole('option', { name: 'Travel' });
  fireEvent.change(form.getByLabelText('Budget scope'), { target: { value: scope } });
  fireEvent.change(form.getByLabelText('Limit amount'), { target: { value: '10.25' } });
  fireEvent.click(form.getByRole('button', { name: 'Save limit' }));

  await screen.findByText('USD 0.00 used of USD 10.25');
  const calls = fetchMock.mock.calls.filter(([path]) => path === scopeUrl);
  expect(calls.map(([, options]) => options.method)).toEqual(['PUT']);
  expect(calls[0][1].headers.get('X-CSRF-Token')).toBe('session-csrf');
  expect(calls[0][1].body).toBe('{"limit":"10.25","create_only":true}');
});

test('a timed-out write must be checked before another save', async () => {
  const month = '2026-04';
  const scopeUrl = `/api/v1/budgets/${month}/business`;
  const saved = {
    month, scope: 'business', scope_label: 'Whole business', currency: 'USD',
    limit: '25.00', used: '0.00',
  };
  let checks = 0;
  fetchMock.mockImplementation(async (path, { method }) => {
    if (path === '/api/v1/auth/session') {
      return session(staffAccount);
    }
    if (path === scopeUrl && method === 'PUT') {
      throw new DOMException('Timed out', 'TimeoutError');
    }
    if (path === scopeUrl) {
      checks += 1;
      return checks === 1 ? reply({}, 503) : reply(saved);
    }
    return reply(checks === 2 && path === `/api/v1/budgets/${month}` ? [saved] : []);
  });

  openPage('/budgets');
  await screen.findByText('No limits set for this month');
  fireEvent.click(screen.getByRole('button', { name: 'Set budget limit' }));
  const form = within(screen.getByRole('dialog', { name: 'Set budget limit' }));
  fireEvent.change(form.getByLabelText('Limit amount'), { target: { value: '25' } });
  fireEvent.click(form.getByRole('button', { name: 'Save limit' }));
  const check = await form.findByRole('button', { name: 'Check current limit' });
  expect(form.queryByRole('button', { name: 'Save limit' })).toBeNull();
  fireEvent.click(check);
  await screen.findByText('USD 0.00 used of USD 25.00');
  const calls = fetchMock.mock.calls.filter(([path]) => path === scopeUrl);
  expect(calls.map(([, options]) => options.method)).toEqual(['PUT', 'GET', 'GET']);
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
  await screen.findByText('No transactions this month.');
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
  await screen.findByText('No transactions this month.');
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
  await screen.findByText('No transactions this month.');
  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
  expect(screen.queryByRole('navigation', { name: 'Workspace' })).toBeNull();
  expect(screen.getByRole('status').textContent).toMatch(/signing out/i);
  await act(async () => finish(reply(null, 204)));
  expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy();
  expect(screen.getByRole('status').textContent).toMatch(/signed out/i);
  const [path, init] = fetchMock.mock.calls[1];
  expect(path).toBe('/api/v1/auth/logout');
  expect(init.headers.get('X-CSRF-Token')).toBe('session-csrf');
});
