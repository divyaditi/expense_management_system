import { useState } from 'react';
import { ErrorBoundary } from 'react-error-boundary';
import { apiRequest } from './api/client.js';
import {
  Card, EmptyState, ErrorState, LiveStatus, PageHeading, ScrollableTable, Status,
} from './components/Primitives.jsx';
import Workspace from './components/Workspace.jsx';

const CONNECTION = {
  idle: { label: 'Not checked', tone: 'neutral' },
  pending: { label: 'Checking connection', tone: 'neutral' },
  connected: { label: 'API reachable', tone: 'success' },
  unavailable: { label: 'API unreachable', tone: 'error' },
};

function Overview() {
  const [connection, setConnection] = useState('idle');
  const { tone, label } = CONNECTION[connection];
  const pending = connection === 'pending';

  async function checkConnection() {
    if (pending) {
      return;
    }

    setConnection('pending');
    try {
      const result = await apiRequest('/api/health', { cache: 'no-store' });
      setConnection(result?.status === 'ok' ? 'connected' : 'unavailable');
    } catch {
      setConnection('unavailable');
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="Finance workspace"
        title="Overview"
        description="A shared workspace for business income and expenses."
        actions={(
          <button type="button" className="btn btn-teal" aria-disabled={pending}
            onClick={checkConnection}>
            Check API connection
          </button>
        )}
      />
      <section className="preview-banner" aria-labelledby="preview-title">
        <div>
          <p className="eyebrow">Workspace preview</p>
          <h2 id="preview-title">Your finances, in one place.</h2>
          <p>Explore the workspace layout. This preview does not show live business records.</p>
        </div>
        <LiveStatus><Status tone={tone}>{label}</Status></LiveStatus>
      </section>
      {connection === 'unavailable' && (
        <ErrorState title="Could not reach the API">
          Confirm the server is running, then check the connection again.
        </ErrorState>
      )}
      <div className="overview-grid">
        <Card title="Recent activity">
          <EmptyState title="No activity to show">
            This preview does not load transactions or balances.
          </EmptyState>
        </Card>
        <Card title="Workspace details">
          <ScrollableTable label="Workspace configuration">
            <thead>
              <tr><th scope="col">Setting</th><th scope="col">Value</th></tr>
            </thead>
            <tbody>
              <tr><th scope="row">Business currency</th><td>Not configured</td></tr>
              <tr><th scope="row">Reporting period</th><td>Not configured</td></tr>
              <tr><th scope="row">Business records</th><td>Not loaded</td></tr>
            </tbody>
          </ScrollableTable>
        </Card>
      </div>
    </>
  );
}

const ROUTE_GROUPS = [
  { label: 'General', routes: [{ path: '/', title: 'Overview', Component: Overview }] },
];

function RouteError({ resetErrorBoundary }) {
  return (
    <ErrorState
      title="Could not display this page"
      actions={(
        <button type="button" className="btn btn-teal" onClick={() => resetErrorBoundary()}>
          Try again
        </button>
      )}
    >
      Try again or choose a page in the workspace menu.
    </ErrorState>
  );
}

export default function App({ pathname }) {
  const route = ROUTE_GROUPS.flatMap(({ routes }) => routes).find(({ path }) => path === pathname);
  const RouteContent = route?.Component;

  return (
    <Workspace groups={ROUTE_GROUPS} route={route}>
      {RouteContent ? (
        <ErrorBoundary key={route.path} FallbackComponent={RouteError}>
          <RouteContent />
        </ErrorBoundary>
      ) : (
        <PageHeading title="Page not found" description="Choose an available page in the menu." />
      )}
    </Workspace>
  );
}
