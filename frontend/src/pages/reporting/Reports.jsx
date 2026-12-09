import { useEffect, useRef, useState } from 'react';
import MonthSelector from '../../components/MonthSelector.jsx';
import {
  Card, EmptyState, ErrorState, LiveStatus, PageHeading, ScrollableTable,
} from '../../components/Primitives.jsx';
import { transactionsRoute } from '../../routes.js';
import { useRecordQuery } from '../records/RecordControls.jsx';
import {
  moneyUnits, readMonth, ReportingLink, ReportingResource, shareLabel, sharePoints, TotalCard,
} from './ReportingControls.jsx';

function ReportSummary({ data, month }) {
  const { currency, income_total: income, expense_total: expenses, category_spending: categories } = data;
  const total = moneyUnits(expenses);

  return (
    <div className="d-grid gap-3">
      <div className="row g-3">
        <div className="col-sm-6"><TotalCard title="Total income" value={`${currency} ${income}`} /></div>
        <div className="col-sm-6"><TotalCard title="Total expenses" value={`${currency} ${expenses}`} /></div>
      </div>
      <Card title="Spending by category">
        {categories.length === 0 ? (
          <EmptyState title="No expenses this month">There is no spending to group by category.</EmptyState>
        ) : (
          <ScrollableTable label={`Spending by category for ${month}`}>
            <thead><tr>
              <th scope="col">Category</th>
              <th scope="col" className="numeric">Amount</th>
              <th scope="col" className="numeric">Share of expenses</th>
            </tr></thead>
            <tbody>{categories.map(({ category_id: id, label, amount }) => (
              <tr key={id}>
                <th scope="row" className="text-break">{label}</th>
                <td className="numeric">{currency} {amount}</td>
                <td className="numeric">{shareLabel(sharePoints(moneyUnits(amount), total))}</td>
              </tr>
            ))}</tbody>
          </ScrollableTable>
        )}
      </Card>
    </div>
  );
}

function ReportMonth({ request, month, revision }) {
  const [retry, setRetry] = useState(0);
  const report = useRecordQuery(request, `/api/v1/reports/${month}`, `${revision}:${retry}`, readMonth);

  return (
    <ReportingResource {...report} label={`report for ${month}`}
      onRetry={() => setRetry((current) => current + 1)}>
      {report.data && <ReportSummary month={month} data={report.data} />}
    </ReportingResource>
  );
}

function downloadCsv(blob, month) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `expense-report-${month}.csv`;
  document.body.append(link);
  try {
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export default function Reports({ request, month, onMonthChange, revision, onNavigate }) {
  const [exportState, setExportState] = useState(null);
  const exportController = useRef(null);

  useEffect(() => () => exportController.current?.abort(), []);

  async function exportCsv() {
    if (!month || exportController.current) {
      return;
    }
    const exportMonth = month;
    const controller = new AbortController();
    exportController.current = controller;
    setExportState({ status: 'pending', month: exportMonth });

    try {
      const response = await request(`/api/v1/reports/${exportMonth}/csv`, {
        cache: 'no-store', rawResponse: true, signal: controller.signal,
      });
      const mediaType = response.headers.get('content-type')?.split(';')[0];
      if (mediaType !== 'text/csv') {
        throw new Error('Invalid CSV response.');
      }
      const blob = await response.blob();
      if (!controller.signal.aborted) {
        downloadCsv(blob, exportMonth);
        setExportState({ status: 'downloaded', month: exportMonth });
      }
    } catch {
      if (!controller.signal.aborted) {
        setExportState({ status: 'error', month: exportMonth });
      }
    } finally {
      exportController.current = null;
    }
  }

  const pending = exportState?.status === 'pending';
  const exportFailed = exportState?.status === 'error' && exportState.month === month;

  return (
    <>
      <PageHeading eyebrow="Finance workspace" title="Reports"
        description="Review monthly totals and export a CSV report."
        actions={month && (
          <button type="button" className="btn btn-teal" aria-disabled={pending} onClick={exportCsv}>
            {exportFailed ? 'Retry CSV export' : 'Export CSV'}
          </button>
        )} />
      {month ? (
        <>
          <div className="d-flex align-items-center justify-content-between flex-wrap gap-2 mb-3">
            <MonthSelector month={month} onMonthChange={onMonthChange} />
            <ReportingLink to={transactionsRoute(month)} onNavigate={onNavigate}>
              View transactions
            </ReportingLink>
          </div>
          <LiveStatus>
            {pending && <p>Preparing CSV for {exportState.month}…</p>}
            {exportState?.status === 'downloaded' && <p>CSV download started for {exportState.month}.</p>}
            {exportState?.status === 'error' && (
              <p>Could not export CSV for {exportState.month}. {exportFailed
                ? 'Try again.' : 'Select that month to retry.'}</p>
            )}
          </LiveStatus>
          <ReportMonth key={month} request={request} month={month} revision={revision} />
        </>
      ) : (
        <ErrorState title="Reporting month unavailable">Business reporting is not configured.</ErrorState>
      )}
    </>
  );
}
