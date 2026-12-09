import { useId, useRef, useState } from 'react';
import MonthSelector from '../../components/MonthSelector.jsx';
import {
  Card, EmptyState, FormField, LiveStatus, PageHeading, ScrollableTable,
} from '../../components/Primitives.jsx';
import {
  CATEGORIES_URL, FormProblem, RecordDialog, ResourceState, useRecordQuery,
} from './RecordControls.jsx';

const TRANSACTIONS_URL = '/api/v1/transactions';

function SelectField({ name, label, error, children, ...props }) {
  const id = useId();
  return (
    <div className="mb-3">
      <label className="form-label" htmlFor={id}>{label}</label>
      <select {...props} id={id} name={name} required
        className={`form-select${error ? ' is-invalid' : ''}`}
        aria-invalid={error ? true : undefined} aria-describedby={error ? `${id}-error` : undefined}>
        {children}
      </select>
      {error && <div id={`${id}-error`} className="field-error">{error}</div>}
    </div>
  );
}

function validate(draft, categoryVerified) {
  const fields = {};
  if (!/^[1-9]\d{3}-\d{2}-\d{2}$/.test(draft.transaction_date)) {
    fields.transaction_date = 'Enter a valid transaction date.';
  }
  if (!/^\d+(\.\d+)?$/.test(draft.amount) || !/[1-9]/.test(draft.amount)) {
    fields.amount = 'Enter a positive amount using digits and a decimal point.';
  }
  if (draft.type === 'expense' && !categoryVerified) {
    fields.category_id = 'Choose an expense category.';
  }
  return fields;
}

export function TransactionDialog({
  action, record, month, currency, categories, request, onClose, onCommit, onConflict,
  onCategoryRetry, onUnconfirmedCreate, fallbackRef,
}) {
  const deleting = action === 'delete';
  const [draft, setDraft] = useState({
    type: record?.type ?? 'expense',
    transaction_date: record?.transaction_date ?? `${month}-01`,
    amount: record?.amount ?? '',
    category_id: record?.category_id ?? '',
    description: record?.description ?? '',
  });
  const [failure, setFailure] = useState(null);
  const [pending, setPending] = useState(false);
  const formRef = useRef(null);
  const fields = failure?.fields ?? {};
  const { data: categoryOptions, error: categoryError } = categories;
  const expense = !deleting && draft.type === 'expense';
  const categoryVerified = categoryOptions?.some(({ id }) => id === draft.category_id);
  const locked = pending || Boolean(failure?.unconfirmedMonth);
  const submissionBlocked = locked || Boolean(failure?.conflict) || (expense && !categoryOptions);
  const titles = { add: 'Add transaction', edit: 'Edit transaction', delete: 'Delete transaction?' };
  const deleteDescription = deleting && (
    <>
      Delete the {record.type} of {currency} {record.amount} dated {record.transaction_date}?
      It will no longer count toward active totals. Deleted values may remain in audit history
      subject to the applicable retention policy.
    </>
  );

  function change(event) {
    const { name, value } = event.currentTarget;
    setDraft((current) => ({ ...current, [name]: value }));
  }

  async function submit(event) {
    event.preventDefault();
    if (submissionBlocked) {
      return;
    }
    const errors = deleting ? {} : validate(draft, categoryVerified);
    if (Object.keys(errors).length > 0) {
      setFailure({ message: 'Correct the highlighted fields and try again.', fields: errors });
      return;
    }
    setPending(true);
    setFailure(null);
    const url = record ? `${TRANSACTIONS_URL}/${encodeURIComponent(record.id)}` : TRANSACTIONS_URL;
    const json = {
      ...draft,
      category_id: draft.type === 'expense' ? draft.category_id : null,
      description: draft.description || null,
      ...(record ? { expected_version: record.version } : {}),
    };
    try {
      const saved = await request(url, deleting
        ? { method: 'DELETE', headers: { 'If-Match': String(record.version) } }
        : { method: record ? 'PATCH' : 'POST', json });
      onCommit(action, deleting ? undefined : saved.transaction_date.slice(0, 7));
    } catch (error) {
      if (record && (error.status === 409 || error.status === 404)) {
        onConflict();
        setFailure({
          conflict: true,
          message: 'This transaction changed or was removed. Close this dialog and review the refreshed list before trying again.',
        });
      } else if (error.status === 422) {
        setFailure({ message: error.message, fields: error.fieldErrors });
      } else if (action === 'add' && (
        !error.status || error.status === 408 || error.status >= 500
      )) {
        const targetMonth = draft.transaction_date.slice(0, 7);
        setFailure({
          unconfirmedMonth: targetMonth,
          message: `Could not confirm whether the transaction was saved. Review the refreshed list for ${targetMonth} before adding it again.`,
        });
        onUnconfirmedCreate(targetMonth);
      } else {
        setFailure({ message: 'Could not confirm the change. Check the transaction list before trying again.' });
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <RecordDialog title={titles[action]} description={deleteDescription}
      initialField={deleting ? 'cancel' : 'type'}
      fallbackRef={fallbackRef} pending={pending} onClose={onClose}>
      <form ref={formRef} noValidate onSubmit={submit} aria-busy={pending}>
        <FormProblem failure={failure} formRef={formRef} />
        {!deleting && (
          <>
            <SelectField label="Type" name="type" value={draft.type} onChange={change}
              error={fields.type} disabled={locked}>
              <option value="expense">Expense</option>
              <option value="income">Income</option>
            </SelectField>
            <FormField label="Date" name="transaction_date" type="date" required min="1000-01-01"
              max="9999-12-31" value={draft.transaction_date} onChange={change}
              error={fields.transaction_date} readOnly={locked} />
            <FormField label={`Amount (${currency})`} name="amount" inputMode="decimal" required
              maxLength={50} value={draft.amount} onChange={change} error={fields.amount}
              readOnly={locked} />
            {expense && (
              <>
                <SelectField label="Expense category" name="category_id"
                  value={categoryVerified ? draft.category_id : ''} onChange={change}
                  error={fields.category_id || (categoryOptions && draft.category_id && !categoryVerified
                    ? 'This category is no longer available. Choose another category.' : undefined)}
                  disabled={locked || !categoryOptions}>
                  <option value="">Choose a category</option>
                  {categoryOptions?.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
                </SelectField>
                {!categoryOptions && !failure?.unconfirmedMonth && (
                  <LiveStatus>
                    <p>{categoryError ? 'Expense categories are unavailable.' : 'Loading expense categories…'}</p>
                    <button type="button" className="btn btn-shell mb-3"
                      aria-disabled={pending || !categoryError}
                      onClick={() => { if (categoryError && !pending) onCategoryRetry(); }}>
                      Reload categories
                    </button>
                  </LiveStatus>
                )}
              </>
            )}
            <FormField label="Description (optional)" name="description" maxLength={2000}
              value={draft.description} onChange={change} error={fields.description}
              readOnly={locked} />
          </>
        )}
        <div className="dialog-actions">
          <button type="button" name="cancel" className="btn btn-shell" onClick={onClose}
            disabled={pending}>
            {failure?.unconfirmedMonth ? 'Review transactions' : (failure?.conflict ? 'Close' : 'Cancel')}
          </button>
          {!failure?.unconfirmedMonth && (
            <button type="submit" className={`btn ${deleting ? 'btn-danger' : 'btn-teal'}`}
              aria-disabled={submissionBlocked}>
              {pending ? 'Saving…' : (deleting ? 'Delete transaction' : 'Save transaction')}
            </button>
          )}
        </div>
      </form>
    </RecordDialog>
  );
}

export default function Transactions({ request, month, onMonthChange, revision, onRecordsChanged }) {
  const [retry, setRetry] = useState(0);
  const [categoryRetry, setCategoryRetry] = useState(0);
  const [unconfirmedMonth, setUnconfirmedMonth] = useState(null);
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState('');
  const addRef = useRef(null);
  const queryRevision = `${revision}:${retry}`;
  const records = useRecordQuery(request, `${TRANSACTIONS_URL}?month=${month}`, queryRevision);
  const categories = useRecordQuery(request, CATEGORIES_URL, `${revision}:${categoryRetry}`);
  const categoryNames = new Map(categories.data?.map(({ id, name }) => [id, name]));
  const currency = records.data?.currency;
  const canAdd = Boolean(currency) && (!unconfirmedMonth || month === unconfirmedMonth);

  function refresh() {
    setRetry((value) => value + 1);
  }

  function retryCategories() {
    setCategoryRetry((value) => value + 1);
  }

  function unconfirmedCreate(targetMonth) {
    setUnconfirmedMonth(targetMonth);
    onMonthChange(targetMonth);
    onRecordsChanged();
  }

  function open(action, record) {
    if (action === 'add') {
      setUnconfirmedMonth(null);
    }
    setNotice('');
    setDialog({ action, record, currency });
  }

  function committed(action, targetMonth) {
    setDialog(null);
    onRecordsChanged();
    if (action === 'delete') {
      setNotice('Transaction deleted and removed from active totals.');
    } else if (targetMonth !== month) {
      onMonthChange(targetMonth);
      setNotice(action === 'edit' ? `Transaction moved to ${targetMonth}.`
        : `Transaction added to ${targetMonth}.`);
    } else {
      setNotice(action === 'edit' ? 'Transaction updated.' : 'Transaction added.');
    }
  }

  return (
    <>
      <PageHeading eyebrow="Financial records" title="Transactions"
        description="Add and correct income and expenses for the selected reporting month."
        actions={(
          <button ref={addRef} type="button" className="btn btn-teal" aria-disabled={!canAdd}
            onClick={() => { if (canAdd) open('add'); }}>Add transaction</button>
        )} />
      <div className="d-inline-block">
        <MonthSelector month={month} onMonthChange={(value) => {
          setNotice('');
          onMonthChange(value);
        }} />
      </div>
      <LiveStatus>{notice && <p className="status-success">{notice}</p>}</LiveStatus>
      {unconfirmedMonth && (
        <LiveStatus><p>
          A save for {unconfirmedMonth} was not confirmed. Check the transactions for that month
          before adding the transaction again.
        </p></LiveStatus>
      )}
      {categories.error && (
        <p role="status" className="mb-3">
          Expense categories are unavailable.{' '}
          <button type="button" className="btn btn-shell" onClick={retryCategories}>Reload categories</button>
        </p>
      )}
      <Card title={`Transactions for ${month}`}>
        <ResourceState {...records} label="transactions" onRetry={refresh}>
          {records.data?.entries.length === 0 ? (
            <EmptyState title="No transactions this month">Add an income or expense to get started.</EmptyState>
          ) : (
            <ScrollableTable label={`Transactions for ${month}`}>
              <thead><tr>
                <th scope="col">Date</th><th scope="col">Description</th><th scope="col">Type</th>
                <th scope="col">Category</th><th scope="col" className="numeric">Amount</th>
                <th scope="col">Actions</th>
              </tr></thead>
              <tbody>{records.data?.entries.map((record) => (
                <tr key={record.id}>
                  <td>{record.transaction_date}</td><td>{record.description || '—'}</td>
                  <td className="text-capitalize">{record.type}</td>
                  <td>{record.category_id ? categoryNames.get(record.category_id) ?? 'Unavailable' : '—'}</td>
                  <td className="numeric">{currency} {record.amount}</td>
                  <td><div className="d-flex gap-2">
                    <button type="button" className="btn btn-shell" onClick={() => open('edit', record)}>
                      Edit<span className="visually-hidden"> {record.description || record.transaction_date}</span>
                    </button>
                    <button type="button" className="btn btn-shell" onClick={() => open('delete', record)}>
                      Delete<span className="visually-hidden"> {record.description || record.transaction_date}</span>
                    </button>
                  </div></td>
                </tr>
              ))}</tbody>
            </ScrollableTable>
          )}
        </ResourceState>
      </Card>
      {dialog && (
        <TransactionDialog {...dialog} month={month} categories={categories}
          request={request} fallbackRef={addRef} onCommit={committed} onConflict={refresh}
          onCategoryRetry={retryCategories} onUnconfirmedCreate={unconfirmedCreate}
          onClose={() => setDialog(null)} />
      )}
    </>
  );
}
