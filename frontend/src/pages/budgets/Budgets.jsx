import { useId, useRef, useState } from 'react';
import BudgetUsage from '../../components/BudgetUsage.jsx';
import MonthSelector from '../../components/MonthSelector.jsx';
import {
  Card, EmptyState, FormField, LiveStatus, ModalDialog, PageHeading,
} from '../../components/Primitives.jsx';
import { CATEGORIES_URL, FormProblem, ResourceState, useRecordQuery } from '../records/RecordControls.jsx';

const BUDGETS_URL = '/api/v1/budgets';
const BUSINESS_SCOPE = 'business';
const REQUEST_TIMEOUT_MS = 10000;

function normalizeAmount(value) {
  const [whole, fraction = ''] = value.split('.');
  return `${whole.replace(/^0+(?=\d)/, '')}.${fraction.replace(/0+$/, '')}`;
}

function ScopePicker({ scope, options, categories, onChange, onRetry, disabled, error }) {
  const scopeId = useId();
  return (
    <div className="mb-3">
      <label htmlFor={scopeId} className="form-label">Budget scope</label>
      <select id={scopeId} className={`form-select${error ? ' is-invalid' : ''}`} name="scope"
        value={scope} disabled={disabled} onChange={(event) => onChange(event.currentTarget.value)}
        aria-invalid={error ? true : undefined} aria-describedby={error ? `${scopeId}-error` : undefined}>
        {options.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
      </select>
      {error && <div className="field-error" id={`${scopeId}-error`}>{error}</div>}
      {categories.error && (
        <div className="form-text">
          Categories could not be loaded. You can still choose Whole business.{' '}
          <button type="button" disabled={disabled} className="btn btn-sm btn-shell"
            onClick={onRetry}>Retry categories</button>
        </div>
      )}
      {!categories.data && !categories.error && <LiveStatus>Loading categories…</LiveStatus>}
    </div>
  );
}

function BudgetDialog({ request, month, budgets, editing, fallbackRef, onClose, onEdit, onSaved }) {
  const [scope, setScope] = useState(BUSINESS_SCOPE);
  const [amount, setAmount] = useState(editing?.limit ?? '');
  const [pending, setPending] = useState('');
  const [failure, setFailure] = useState(null);
  const [discovered, setDiscovered] = useState(null);
  const [unconfirmed, setUnconfirmed] = useState(null);
  const [categoryRetry, setCategoryRetry] = useState(0);
  const formRef = useRef(null);
  const categories = useRecordQuery(request, editing ? null : CATEGORIES_URL, categoryRetry,
    readScopeOptions);
  const options = [{ value: BUSINESS_SCOPE, label: 'Whole business' }];
  categories.data?.forEach(({ id, name }) => options.push({ value: `category:${id}`, label: name }));
  const activeScope = editing?.scope ?? scope;
  const existing = !editing && (discovered?.scope === scope
    ? discovered : budgets.find((budget) => budget.scope === scope));
  const currency = editing?.currency ?? budgets[0]?.currency;
  const fields = failure?.fields ?? {};
  const locked = Boolean(pending || unconfirmed);

  async function checkCurrent(attempt) {
    const { url, limit, conflict } = attempt;
    setPending('Checking the current limit…');
    setFailure(null);
    try {
      const current = await request(url, {
        cache: 'no-store', signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      });
      if (current?.scope !== activeScope || current?.month !== month
        || (current.limit !== null && typeof current.limit !== 'string')) {
        throw new TypeError('Invalid scoped limit response.');
      }
      setUnconfirmed(null);
      if (!conflict && current.limit !== null
        && normalizeAmount(current.limit) === normalizeAmount(limit)) {
        onSaved();
      } else if (!editing && current.limit !== null) {
        setDiscovered(current);
        setFailure({ message: 'This scope already has a limit. Choose Edit limit to change it.' });
      } else {
        setFailure({ message: 'The requested limit could not be confirmed. You can try saving again.' });
      }
    } catch {
      setUnconfirmed(attempt);
      setFailure({ message: 'Could not check the current limit. Check again before trying to save.' });
    } finally {
      setPending('');
    }
  }

  function closeWhenIdle() {
    if (!pending) {
      onClose();
    }
  }

  async function save(event) {
    event.preventDefault();
    if (pending) {
      return;
    }
    if (unconfirmed) {
      await checkCurrent(unconfirmed);
      return;
    }
    if (existing) {
      return;
    }
    const limit = amount.trim();
    if (!/^\d+(\.\d+)?$/.test(limit) || !/[1-9]/.test(limit)) {
      setFailure({
        fields: { limit: 'Enter a positive amount using digits and a decimal point.' },
        message: 'Check the budget limit and try again.',
      });
      return;
    }
    setFailure(null);
    setPending('Saving the budget limit…');
    const url = `${BUDGETS_URL}/${month}/${encodeURIComponent(activeScope)}`;
    const signal = AbortSignal.timeout(REQUEST_TIMEOUT_MS);
    try {
      await request(url, {
        method: 'PUT', signal, json: editing ? { limit } : { limit, create_only: true },
      });
      onSaved();
    } catch (error) {
      const conflict = error.code === 'budget_limit_exists';
      if (conflict || signal.aborted || !error.status || error.status >= 500) {
        await checkCurrent({ url, limit, conflict });
      } else if (error.code === 'budget_creation_policy_pending') {
        setFailure({ message: 'This limit cannot be set because current spending already meets a threshold.' });
      } else if (error.status === 422) {
        setFailure({
          fields: error.fieldErrors?.limit ? {
            ...error.fieldErrors, limit: 'Enter a valid amount for the configured currency and precision.',
          } : error.fieldErrors,
          message: 'Check the scope and limit, then try again.',
        });
      } else {
        setFailure({ message: 'Could not save the budget limit. Try again.' });
      }
    } finally {
      setPending('');
    }
  }

  return (
    <ModalDialog title={editing ? 'Edit limit' : 'Set budget limit'}
      description={editing ? `${editing.scope_label} · Reporting month ${month}` : `Reporting month ${month}`}
      initialField={editing ? 'limit' : 'scope'} fallbackRef={fallbackRef} pending={Boolean(pending)}
      onClose={closeWhenIdle}>
      <form ref={formRef} noValidate onSubmit={save}>
        <LiveStatus>{pending}</LiveStatus>
        <FormProblem failure={failure} formRef={formRef} />
        {!editing && (
          <ScopePicker scope={scope} options={options} categories={categories} disabled={locked}
            error={fields.scope} onRetry={() => setCategoryRetry((current) => current + 1)}
            onChange={(nextScope) => { setScope(nextScope); setFailure(null); }} />
        )}
        {existing ? (
          <p>Existing limit: {existing.currency} {existing.limit}. Use Edit limit to change it.</p>
        ) : (
          <FormField label={currency ? `Limit amount (${currency})` : 'Limit amount'}
            hint="Use the configured business currency." name="limit" inputMode="decimal"
            required disabled={locked} value={amount} error={fields.limit}
            onChange={(event) => { setAmount(event.currentTarget.value); setFailure(null); }} />
        )}
        <div className="dialog-actions">
          <button type="button" className="btn btn-shell" aria-disabled={Boolean(pending)}
            onClick={closeWhenIdle}>Cancel</button>
          {existing ? (
            <button type="button" className="btn btn-teal" onClick={() => onEdit(existing)}>
              Edit limit
            </button>
          ) : (
            <button type="submit" className="btn btn-teal" aria-disabled={Boolean(pending)}>
              {unconfirmed ? 'Check current limit' : 'Save limit'}
            </button>
          )}
        </div>
      </form>
    </ModalDialog>
  );
}

async function readScopeOptions(request, url, signal) {
  if (url) {
    return request(url, { signal, cache: 'no-store' });
  }
  return [];
}

export default function Budgets({ request, month, onMonthChange, revision, onRecordsChanged }) {
  const [retry, setRetry] = useState(0);
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState('');
  const setButton = useRef(null);
  const { data, error } = useRecordQuery(request, `${BUDGETS_URL}/${month}`, `${revision}:${retry}`);
  const budgets = data && [...data].sort((first, second) => (
    Number(second.scope === BUSINESS_SCOPE) - Number(first.scope === BUSINESS_SCOPE)
  ));

  function openEdit(budget) {
    setNotice('');
    setDialog({ budget });
  }

  function saved() {
    setDialog(null);
    setNotice('Budget limit saved.');
    onRecordsChanged();
  }

  return (
    <>
      <PageHeading eyebrow="Planning" title="Budgets"
        description="Set monthly spending limits and compare them with current expenses."
        actions={(
          <button ref={setButton} type="button" className="btn btn-teal" aria-disabled={!budgets}
            onClick={() => {
              if (budgets) {
                setNotice('');
                setDialog({});
              }
            }}>Set budget limit</button>
        )} />
      <div className="d-inline-block">
        <MonthSelector month={month} onMonthChange={(nextMonth) => {
          setNotice('');
          setDialog(null);
          onMonthChange(nextMonth);
        }} />
      </div>
      {notice && <LiveStatus><p>{notice}</p></LiveStatus>}
      <Card title="Current usage">
        <ResourceState data={budgets} error={error} label="monthly budgets"
          onRetry={() => setRetry((current) => current + 1)}>
          {budgets?.length === 0 && (
            <EmptyState title="No limits set for this month">
              Set a limit for the whole business or for an expense category.
            </EmptyState>
          )}
          {budgets?.length > 0 && (
            <ul className="list-unstyled mb-0">
              {budgets.map((budget) => (
                <BudgetUsage key={budget.scope} budget={budget} onEdit={openEdit} />
              ))}
            </ul>
          )}
        </ResourceState>
      </Card>
      {dialog && budgets && (
        <BudgetDialog key={dialog.budget?.scope ?? 'set'} request={request} month={month}
          budgets={budgets} editing={dialog.budget} fallbackRef={setButton}
          onClose={() => setDialog(null)} onEdit={openEdit} onSaved={saved} />
      )}
    </>
  );
}
