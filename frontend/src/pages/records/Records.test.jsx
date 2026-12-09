import { act, fireEvent, render, screen, within } from '@testing-library/react';
import App from '../../App.jsx';
import { readBrowserRoute } from '../../routes.js';

const restoreFetch = Object.getOwnPropertyDescriptor(globalThis, 'fetch');
const dialog = HTMLDialogElement.prototype;
const restoreShowModal = Object.getOwnPropertyDescriptor(dialog, 'showModal');
const restoreClose = Object.getOwnPropertyDescriptor(dialog, 'close');
const account = { id: 'account', name: 'Workspace member', role: 'staff' };
const record = {
  id: 'transaction', type: 'expense', transaction_date: '2025-03-06', amount: '12.50',
  category_id: 'travel', description: 'Train fare', version: 1,
};

function restore(target, property, descriptor) {
  if (descriptor) {
    Object.defineProperty(target, property, descriptor);
  } else {
    Reflect.deleteProperty(target, property);
  }
}

function reply(body, status = 200) {
  return {
    ok: status < 400, status, headers: new Headers({ 'Content-Type': 'application/json' }),
    json: async () => body,
  };
}

function openPage(url, handler, { reviewer = false, capability, categories } = {}) {
  globalThis.fetch = jest.fn(async (path, options) => {
    if (path === '/api/v1/auth/session') {
      return reply({ account, csrf_token: 'test-csrf', reporting_month: '2025-02' });
    }
    if (path === '/api/v1/transaction-audit/capability') {
      return capability ? capability() : reply({ can_review: reviewer });
    }
    if (path === '/api/v1/categories') {
      return categories ? categories() : reply([{ id: 'travel', name: 'Travel' }]);
    }
    return handler(path, options);
  });
  window.history.replaceState(null, '', url);
  render(<App initialRoute={readBrowserRoute()} />);
}

function openDialog(buttonName, dialogName) {
  const trigger = screen.getByRole('button', { name: buttonName });
  trigger.focus();
  fireEvent.click(trigger);
  return within(screen.getByRole('dialog', { name: dialogName }));
}

beforeEach(() => {
  dialog.showModal = function showModal() { this.setAttribute('open', ''); };
  dialog.close = function close() { this.removeAttribute('open'); };
});

afterEach(() => {
  restore(globalThis, 'fetch', restoreFetch);
  restore(dialog, 'showModal', restoreShowModal);
  restore(dialog, 'close', restoreClose);
  window.history.replaceState(null, '', '/');
});

/** FEAT-002, TASK-003, AC-003: invalid input keeps the draft, focuses correction, and saves. */
test('correcting a rejected decimal by keyboard saves the record in the target month', async () => {
  let saved;
  openPage('/transactions', (path, options) => {
    if (options.method === 'POST') {
      const payload = JSON.parse(options.body);
      expect(options.headers.get('X-CSRF-Token')).toBe('test-csrf');
      if (payload.amount === '1.005') {
        return reply({ message: 'Check the amount.', field_errors: { amount: 'Use two decimal places.' } }, 422);
      }
      expect(payload).toMatchObject({ amount: '1.05', category_id: null, type: 'income' });
      saved = { ...record, ...payload };
      return reply(saved, 201);
    }
    const month = new URLSearchParams(path.split('?')[1]).get('month');
    return reply({ month, currency: 'USD', entries: saved?.transaction_date.startsWith(month) ? [saved] : [] });
  });
  await screen.findByRole('heading', { name: 'No transactions this month' });
  const modal = openDialog('Add transaction', 'Add transaction');
  const type = modal.getByLabelText('Type');
  expect(document.activeElement).toBe(type);
  fireEvent.change(type, { target: { value: 'income' } });
  expect(modal.queryByLabelText('Expense category')).toBeNull();
  const date = modal.getByLabelText('Date');
  const monthBefore = screen.getByLabelText('Reporting month').value;
  const targetMonth = monthBefore === '2025-03' ? '2025-04' : '2025-03';
  fireEvent.change(date, { target: { value: `${targetMonth}-06` } });
  const description = modal.getByLabelText('Description (optional)');
  fireEvent.change(description, { target: { value: 'Keyboard correction' } });
  const amount = modal.getByLabelText('Amount (USD)');
  fireEvent.change(amount, { target: { value: '1.005' } });
  fireEvent.submit(amount.form);
  await modal.findByText('Use two decimal places.');
  expect(document.activeElement).toBe(amount);
  expect(amount.getAttribute('aria-invalid')).toBe('true');
  expect(amount.value).toBe('1.005');
  expect(description.value).toBe('Keyboard correction');
  fireEvent.change(amount, { target: { value: '1.05' } });
  fireEvent.submit(amount.form);
  await screen.findByRole('cell', { name: 'Keyboard correction' });
  expect(screen.getByLabelText('Reporting month').value).toBe(targetMonth);
  expect(screen.getByText(`Transaction added to ${targetMonth}.`)).toBeTruthy();
  expect(screen.queryByRole('dialog')).toBeNull();
  fireEvent.click(screen.getByRole('link', { name: 'Categories' }));
  await screen.findByRole('rowheader', { name: 'Travel' });
  fireEvent.click(screen.getByRole('link', { name: 'Transactions' }));
  await screen.findByRole('cell', { name: 'Keyboard correction' });
  expect(screen.getByLabelText('Reporting month').value).toBe(targetMonth);
});

/** FEAT-002, TASK-003, AC-003: a stale edit keeps the draft and refetches the latest version. */
test('stale edits show a conflict without silently resubmitting against the new version', async () => {
  let latest = record;
  openPage('/transactions', (path, options) => {
    if (options.method === 'PATCH') {
      expect(JSON.parse(options.body).expected_version).toBe(1);
      latest = { ...record, amount: '13.00', version: 2 };
      return reply({ code: 'stale_version' }, 409);
    }
    return reply({ currency: 'USD', entries: [latest] });
  });
  await screen.findByRole('cell', { name: 'USD 12.50' });
  const modal = openDialog('Edit Train fare', 'Edit transaction');
  const amount = modal.getByLabelText('Amount (USD)');
  fireEvent.change(amount, { target: { value: '14.00' } });
  fireEvent.submit(amount.form);
  const conflict = await modal.findByRole('alert');
  expect(conflict.textContent).toMatch(/changed or was removed/i);
  expect(document.activeElement).toBe(conflict);
  expect(amount.value).toBe('14.00');
  expect(modal.getByRole('button', { name: 'Save transaction' }).getAttribute('aria-disabled')).toBe('true');
  fireEvent.click(modal.getByRole('button', { name: 'Close' }));
  expect(await screen.findByRole('cell', { name: 'USD 13.00' })).toBeTruthy();
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Add transaction' }));
});

/** FEAT-002, TASK-003, AC-003: server-approved reviewers can inspect before and after values. */
test('an approved reviewer can inspect an edit and return focus to its trigger', async () => {
  const before = { ...record, category_name: 'Travel' };
  const after = { ...before, amount: '15.25', version: 2 };
  openPage('/audit', () => reply([{
    id: 'event', operation: 'edit', actor_name: 'Finance teammate', transaction_id: record.id,
    occurred_at: '2025-03-06T15:04:00Z', before, after,
  }]), { reviewer: true });
  expect(await screen.findByRole('link', { name: 'Audit history' })).toBeTruthy();
  await screen.findByRole('cell', { name: 'Finance teammate' });
  const modal = openDialog('View changes for transaction', 'Transaction changes');
  expect(modal.getByRole('heading', { name: 'Before' }).parentElement.textContent).toContain('12.50');
  expect(modal.getByRole('heading', { name: 'After' }).parentElement.textContent).toContain('15.25');
  const close = modal.getByRole('button', { name: 'Close' });
  expect(document.activeElement).toBe(close);
  fireEvent.click(close);
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'View changes for transaction' }));
});

/** FEAT-002, TASK-003, AC-003: a direct audit route does not bypass reviewer authorization. */
test('a denied audit request exposes neither navigation nor audit details', async () => {
  openPage('/audit', () => reply({}, 403));
  expect(await screen.findByRole('heading', { name: 'Access denied' })).toBeTruthy();
  expect(screen.queryByRole('link', { name: 'Audit history' })).toBeNull();
  expect(screen.queryByRole('table')).toBeNull();
});

/** FEAT-002, TASK-003, AC-003: retrying categories in the dialog preserves the expense draft. */
test('a failed category request blocks an existing expense until its category is verified', async () => {
  const save = jest.fn((options) => reply({ ...record, ...JSON.parse(options.body) }));
  const categories = jest.fn().mockReturnValueOnce(reply({}, 503))
    .mockReturnValue(reply([{ id: 'travel', name: 'Travel' }]));
  openPage('/transactions', (path, options) => (
    options.method === 'PATCH' ? save(options) : reply({ currency: 'USD', entries: [record] })
  ), { categories });
  await screen.findByRole('button', { name: 'Reload categories' });
  fireEvent.change(screen.getByLabelText('Reporting month'), {
    target: { value: record.transaction_date.slice(0, 7) },
  });
  await screen.findByRole('cell', { name: 'Train fare' });
  const modal = openDialog('Edit Train fare', 'Edit transaction');
  const amount = modal.getByLabelText('Amount (USD)');
  fireEvent.change(amount, { target: { value: '14.00' } });
  expect(modal.getByLabelText('Expense category').disabled).toBe(true);
  fireEvent.submit(amount.form);
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(modal.getByRole('button', { name: 'Reload categories' }));
  await modal.findByRole('option', { name: 'Travel' });
  expect(modal.getByLabelText('Expense category').value).toBe('travel');
  expect(amount.value).toBe('14.00');
  await act(async () => {
    fireEvent.submit(amount.form);
  });
  expect(save).toHaveBeenCalledTimes(1);
  expect(JSON.parse(save.mock.calls[0][0].body)).toMatchObject({
    amount: '14.00', category_id: 'travel',
  });
  await screen.findByText('Transaction updated.');
});

/** FEAT-002, TASK-003, AC-003: an uncertain create refreshes its month rather than retrying. */
test('a lost create response blocks resubmission and opens the refreshed target month', async () => {
  const targetMonth = '2025-03';
  let saved;
  const create = jest.fn((options) => {
    saved = { ...record, ...JSON.parse(options.body) };
    throw new TypeError('Response lost');
  });
  openPage('/transactions', (path, options) => {
    if (options.method === 'POST') {
      return create(options);
    }
    return reply({
      currency: 'USD', entries: saved && path.endsWith(targetMonth) ? [saved] : [],
    });
  });
  await screen.findByRole('heading', { name: 'No transactions this month' });
  const modal = openDialog('Add transaction', 'Add transaction');
  fireEvent.change(modal.getByLabelText('Date'), { target: { value: `${targetMonth}-06` } });
  await modal.findByRole('option', { name: 'Travel' });
  fireEvent.change(modal.getByLabelText('Expense category'), { target: { value: 'travel' } });
  fireEvent.change(modal.getByLabelText('Description (optional)'), {
    target: { value: 'Saved before disconnect' },
  });
  const amount = modal.getByLabelText('Amount (USD)');
  fireEvent.change(amount, { target: { value: '12.50' } });
  fireEvent.submit(amount.form);
  await modal.findByRole('alert');
  expect(modal.queryByRole('button', { name: 'Save transaction' })).toBeNull();
  fireEvent.submit(amount.form);
  expect(create).toHaveBeenCalledTimes(1);
  fireEvent.click(modal.getByRole('button', { name: 'Review transactions' }));
  expect(await screen.findByRole('cell', { name: 'Saved before disconnect' })).toBeTruthy();
  expect(screen.getByLabelText('Reporting month').value).toBe(targetMonth);
});

/** FEAT-002, TASK-003, AC-003: reviewer access can recover without loading audit evidence. */
test('a transient audit capability failure can be retried from the workspace', async () => {
  const auditEvents = jest.fn(() => reply([], 403));
  const capability = jest.fn().mockReturnValueOnce(reply({}, 503))
    .mockReturnValue(reply({ can_review: true }));
  openPage('/', (path, options) => {
    if (path === '/api/v1/transaction-audit') {
      return auditEvents(path, options);
    }
    if (path === '/api/v1/dashboard/2025-02') {
      return reply({
        month: '2025-02', currency: 'USD', income_total: '0.00', expense_total: '0.00',
        entry_counts: { income: 0, expense: 0 }, week_buckets: [], category_spending: [],
        budget_usage: [],
      });
    }
    throw new Error(`Unexpected request: ${path}`);
  }, { capability });
  await screen.findByText('No transactions this month.');
  fireEvent.click(await screen.findByRole('button', { name: 'Retry audit access' }));
  const link = await screen.findByRole('link', { name: 'Audit history' });
  expect(auditEvents).not.toHaveBeenCalled();
  fireEvent.click(link);
  expect(await screen.findByRole('heading', { name: 'Access denied' })).toBeTruthy();
  expect(auditEvents).toHaveBeenCalledTimes(1);
});
