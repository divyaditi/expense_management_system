import { useRef, useState } from 'react';
import BudgetUsage from '../../components/BudgetUsage.jsx';
import MonthSelector from '../../components/MonthSelector.jsx';
import { Card, ErrorState, LiveStatus, PageHeading } from '../../components/Primitives.jsx';
import { transactionsRoute } from '../../routes.js';
import { CATEGORIES_URL, useRecordQuery } from '../records/RecordControls.jsx';
import { TransactionDialog } from '../records/Transactions.jsx';
import {
  moneyUnits, readMonth, ReportingLink, ReportingResource, shareLabel, sharePoints, TotalCard,
} from './ReportingControls.jsx';

const CHART_COLORS = ['#07796f', '#7054b8', '#226bbb', '#a55714', '#a33465', '#476432'];

function WeekSpending({ weeks, currency }) {
  const peak = weeks.reduce((maximum, { expense_total: expense }) => {
    const amount = moneyUnits(expense);
    return amount > maximum ? amount : maximum;
  }, 0n);

  return (
    <Card title="Weekly spending">
      <ul className="list-unstyled p-3 mb-0 d-grid gap-3">
        {weeks.map(({ start_day: start, end_day: end, expense_total: expense }) => (
          <li key={start}>
            <div className="d-flex justify-content-between flex-wrap column-gap-2">
              <span>Days {start}–{end}</span><strong>{currency} {expense}</strong>
            </div>
            <div className="progress mt-1" aria-hidden="true">
              <div className="progress-bar" style={{
                width: shareLabel(sharePoints(moneyUnits(expense), peak)),
                backgroundColor: CHART_COLORS[0],
              }} />
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function CategorySpending({ categories, expenseTotal, currency }) {
  const total = moneyUnits(expenseTotal);
  const segments = [];
  let runningTotal = 0n;
  for (const [index, { amount }] of categories.entries()) {
    const start = shareLabel(sharePoints(runningTotal, total));
    runningTotal += moneyUnits(amount);
    const end = shareLabel(sharePoints(runningTotal, total));
    segments.push(`${CHART_COLORS[index % CHART_COLORS.length]} ${start} ${end}`);
  }

  return (
    <Card title="Spending by category">
      {categories.length === 0 ? <p className="p-3 mb-0">No category spending this month.</p> : (
        <div className="p-3">
          <div className="rounded-circle d-grid mx-auto mb-3" aria-hidden="true" style={{
            width: 'min(9rem, 100%)', aspectRatio: '1', placeItems: 'center',
            background: `conic-gradient(${segments.join(', ')})`,
          }}>
            <div className="rounded-circle bg-body" style={{ width: '60%', height: '60%' }} />
          </div>
          <ul className="list-unstyled mb-0 d-grid gap-2">
            {categories.map(({ category_id: id, label, amount }, index) => (
              <li key={id} className="d-flex justify-content-between flex-wrap column-gap-2">
                <span className="text-break">
                  <span className="badge me-2" aria-hidden="true"
                    style={{ backgroundColor: CHART_COLORS[index % CHART_COLORS.length] }}> </span>
                  {label}
                </span>
                <strong>{currency} {amount}</strong>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}

function DashboardSummary({ data, onNavigate }) {
  const {
    currency, income_total: income, expense_total: expenses, entry_counts: counts,
    budget_usage: budgets, week_buckets: weeks, category_spending: categories,
  } = data;
  const business = budgets.find(({ scope }) => scope === 'business');
  const hasBusinessLimit = (business?.limit ?? null) !== null;

  return (
    <div className="d-grid gap-3">
      <div className="row g-3">
        <div className="col-md-4"><TotalCard title="Income" value={`${currency} ${income}`} /></div>
        <div className="col-md-4"><TotalCard title="Spending" value={`${currency} ${expenses}`} /></div>
        <div className="col-md-4">
          <TotalCard title="Business budget used" value={`${currency} ${business?.used ?? expenses}`}
            detail={hasBusinessLimit ? `of ${currency} ${business.limit}` : 'No limit set'} />
        </div>
      </div>
      {counts.income === 0 && counts.expense === 0 && <p className="mb-0">No transactions this month.</p>}
      <div className="row g-3">
        <div className="col-lg-6"><WeekSpending weeks={weeks} currency={currency} /></div>
        <div className="col-lg-6">
          <CategorySpending categories={categories} expenseTotal={expenses} currency={currency} />
        </div>
      </div>
      <Card title="Budget usage">
        <ul className="list-unstyled mb-0">
          {!hasBusinessLimit && (
            <li className="p-3 border-top">
              <h3 className="h6">Whole business</h3>
              <p className="mb-0">{currency} {business?.used ?? expenses} used · No limit set</p>
            </li>
          )}
          {budgets.filter(({ limit }) => limit !== null).map((budget) => (
            <BudgetUsage key={budget.scope} budget={budget} />
          ))}
        </ul>
        <div className="p-3">
          <ReportingLink to="/budgets" onNavigate={onNavigate}>View budgets</ReportingLink>
        </div>
      </Card>
    </div>
  );
}

function DashboardTransaction({ request, month, currency, revision, onCommit, onClose, fallbackRef }) {
  const [retry, setRetry] = useState(0);
  const [unconfirmedMonth, setUnconfirmedMonth] = useState(null);
  const categories = useRecordQuery(request, CATEGORIES_URL, `${revision}:${retry}`);

  return (
    <TransactionDialog action="add" month={month} currency={currency} categories={categories}
      request={request} onCommit={onCommit} fallbackRef={fallbackRef}
      onClose={() => onClose(unconfirmedMonth)} onUnconfirmedCreate={setUnconfirmedMonth}
      onCategoryRetry={() => setRetry((current) => current + 1)} />
  );
}

function DashboardMonth({ request, month, revision, onRecordsChanged, onNavigate }) {
  const [retry, setRetry] = useState(0);
  const [draftCurrency, setDraftCurrency] = useState(null);
  const [notice, setNotice] = useState('');
  const addRef = useRef(null);
  const overview = useRecordQuery(request, `/api/v1/dashboard/${month}`, `${revision}:${retry}`, readMonth);
  const currency = overview.data?.currency;

  function close(unconfirmedMonth) {
    setDraftCurrency(null);
    if (unconfirmedMonth) {
      onRecordsChanged();
      onNavigate(transactionsRoute(unconfirmedMonth));
    }
  }

  function committed(_action, targetMonth) {
    setDraftCurrency(null);
    onRecordsChanged();
    setNotice(`Transaction added to ${targetMonth}.`);
  }

  return (
    <>
      <div className="d-flex flex-wrap gap-2 mb-3">
        <button ref={addRef} type="button" className="btn btn-teal" aria-disabled={!currency}
          onClick={() => { if (currency) setDraftCurrency(currency); }}>Add transaction</button>
      </div>
      <LiveStatus>{notice && <p className="status-success">{notice}</p>}</LiveStatus>
      <ReportingResource {...overview} label={`overview for ${month}`}
        onRetry={() => setRetry((current) => current + 1)}>
        {overview.data && <DashboardSummary data={overview.data} onNavigate={onNavigate} />}
      </ReportingResource>
      {draftCurrency && (
        <DashboardTransaction request={request} month={month} currency={draftCurrency}
          revision={revision} fallbackRef={addRef} onCommit={committed} onClose={close} />
      )}
    </>
  );
}

export default function Dashboard({ name, month, onMonthChange, ...props }) {
  return (
    <>
      <PageHeading eyebrow="Finance workspace" title="Overview" description={`Welcome, ${name}.`} />
      {month ? (
        <>
          <div className="d-inline-block"><MonthSelector month={month} onMonthChange={onMonthChange} /></div>
          <DashboardMonth key={month} month={month} {...props} />
        </>
      ) : (
        <ErrorState title="Reporting month unavailable">Business reporting is not configured.</ErrorState>
      )}
    </>
  );
}
