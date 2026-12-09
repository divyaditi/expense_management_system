import { useEffect, useMemo, useState } from 'react';
import { flushSync } from 'react-dom';
import { ErrorBoundary } from 'react-error-boundary';
import { createApiClient, getSession } from './api/client.js';
import { ErrorState, LiveStatus, PageHeading } from './components/Primitives.jsx';
import Workspace from './components/Workspace.jsx';
import Auth from './pages/account/Auth.jsx';
import StaffAccess from './pages/account/StaffAccess.jsx';
import Alerts from './pages/budgets/Alerts.jsx';
import Budgets from './pages/budgets/Budgets.jsx';
import AuditHistory from './pages/records/AuditHistory.jsx';
import Categories from './pages/records/Categories.jsx';
import Transactions from './pages/records/Transactions.jsx';
import Dashboard from './pages/reporting/Dashboard.jsx';
import Reports from './pages/reporting/Reports.jsx';
import { readBrowserRoute, transactionsRoute } from './routes.js';

const SIGN_IN = '/sign-in';
const PUBLIC_ROUTES = new Set([SIGN_IN, '/accept-invitation', '/request-reset', '/reset']);
const HOME_ROUTE = { path: '/dashboard', title: 'Overview' };
const REPORTS_ROUTE = { path: '/reports', title: 'Reports' };
const STAFF_ROUTE = { path: '/staff', title: 'Staff access' };
const TRANSACTIONS_ROUTE = { path: '/transactions', title: 'Transactions' };
const CATEGORIES_ROUTE = { path: '/categories', title: 'Categories' };
const AUDIT_CAPABILITY_URL = '/api/v1/transaction-audit/capability';
const AUDIT_ROUTE = { path: '/audit', title: 'Audit history' };
const BUDGETS_ROUTE = { path: '/budgets', title: 'Budgets' };
const ALERTS_ROUTE = { path: '/alerts', title: 'Budget alerts' };
const GENERAL_GROUP = { label: 'General', routes: [HOME_ROUTE, REPORTS_ROUTE] };
const BUDGET_GROUP = { label: 'Planning', routes: [BUDGETS_ROUTE, ALERTS_ROUTE] };
const OWNER_GROUP = { label: 'Administration', routes: [STAFF_ROUTE] };

function RouteError({ resetErrorBoundary }) {
  return (
    <ErrorState
      title="Could not display this page"
      actions={(
        <button type="button" className="btn btn-teal" onClick={resetErrorBoundary}>
          Try again
        </button>
      )}
    >
      Try again or choose a page in the workspace menu.
    </ErrorState>
  );
}

export default function App({ initialRoute }) {
  const [location, setLocation] = useState({ ...initialRoute, revision: 0 });
  const { path, credential, revision } = location;
  const [session, setSession] = useState(() => ({
    status: PUBLIC_ROUTES.has(initialRoute.path) ? 'anonymous' : 'checking',
  }));
  const [selectedMonth, setMonth] = useState(null);
  const [recordsRevision, setRecordsRevision] = useState(0);
  const [reviewerCheck, setReviewerCheck] = useState(null);
  const [reviewerRetry, setReviewerRetry] = useState(0);
  const isPublic = PUBLIC_ROUTES.has(path);
  const { status, context, notice, error } = session;
  const defaultMonth = context?.reporting_month;
  const month = defaultMonth ? (location.month ?? selectedMonth ?? defaultMonth) : null;
  const request = useMemo(() => createApiClient({
    getCsrfToken: () => context?.csrf_token,
    onSessionExpired: () => setSession((current) => (
      current.context === context
        ? { status: 'anonymous', notice: 'Your session ended. Please sign in again.' }
        : current
    )),
  }), [context]);

  useEffect(() => {
    if (isPublic || status !== 'active') {
      return undefined;
    }
    const controller = new AbortController();
    async function checkReviewer() {
      try {
        const result = await request(AUDIT_CAPABILITY_URL, {
          cache: 'no-store', signal: controller.signal,
        });
        if (typeof result?.can_review !== 'boolean') {
          throw new TypeError('Invalid audit capability response.');
        }
        if (!controller.signal.aborted) {
          setReviewerCheck({ context, revision: reviewerRetry, allowed: result.can_review });
        }
      } catch (failure) {
        if (!controller.signal.aborted) {
          setReviewerCheck({
            context, revision: reviewerRetry, allowed: false, failed: failure.status !== 403,
          });
        }
      }
    }
    checkReviewer();
    return () => controller.abort();
  }, [context, isPublic, request, reviewerRetry, status]);

  useEffect(() => {
    function handleLocationChange(event) {
      if (event.type === 'hashchange' && event.newURL !== window.location.href) {
        return;
      }
      const next = readBrowserRoute();
      setLocation((current) => (
        current.path === next.path && current.credential === next.credential
          && current.month === next.month
          ? current : { ...next, revision: current.revision + 1 }
      ));
    }

    function handlePageShow(event) {
      if (event.persisted && !PUBLIC_ROUTES.has(window.location.pathname)) {
        flushSync(() => setSession({ status: 'checking' }));
      }
    }

    window.addEventListener('popstate', handleLocationChange);
    window.addEventListener('hashchange', handleLocationChange);
    window.addEventListener('pageshow', handlePageShow);
    return () => {
      window.removeEventListener('popstate', handleLocationChange);
      window.removeEventListener('hashchange', handleLocationChange);
      window.removeEventListener('pageshow', handlePageShow);
    };
  }, []);

  useEffect(() => {
    if (isPublic || session.status !== 'checking') {
      return undefined;
    }

    const controller = new AbortController();
    getSession(controller.signal).then((result) => {
      if (!controller.signal.aborted) {
        setSession({ status: 'active', context: result });
      }
    }).catch((failure) => {
      if (!controller.signal.aborted) {
        setSession({
          status: 'anonymous',
          error: failure.status !== 401 ? 'Could not check your session. Please sign in again.' : '',
        });
      }
    });
    return () => controller.abort();
  }, [isPublic, session]);

  useEffect(() => {
    if (!isPublic && status === 'anonymous') {
      window.history.replaceState(null, '', SIGN_IN);
    }
  }, [isPublic, status]);

  function replaceRoute(nextPath) {
    window.history.replaceState(null, '', nextPath);
    const next = readBrowserRoute();
    setLocation((current) => ({ ...next, revision: current.revision + 1 }));
  }

  function navigate(destination) {
    const { pathname, search } = window.location;
    if (destination !== `${pathname}${search}`) {
      window.history.pushState(null, '', destination);
      const next = readBrowserRoute();
      if (next.month || location.month) {
        setMonth(next.month ?? location.month);
      }
      setLocation((current) => ({ ...next, revision: current.revision + 1, focus: true }));
    }
  }

  function changeTransactionMonth(value) {
    setMonth(value);
    if (window.location.pathname === TRANSACTIONS_ROUTE.path) {
      window.history.replaceState(null, '', transactionsRoute(value));
      setLocation((current) => ({ ...current, month: value }));
    }
  }

  function recordsChanged() {
    setRecordsRevision((current) => current + 1);
  }

  function signedIn(result) {
    setMonth(null);
    setSession({ status: 'active', context: result });
    replaceRoute(HOME_ROUTE.path);
  }

  function passwordSet(message) {
    setSession({ status: 'anonymous', notice: message });
    replaceRoute(SIGN_IN);
  }

  async function signOut() {
    setSession({ status: 'signing-out' });
    replaceRoute(SIGN_IN);
    try {
      await request('/api/v1/auth/logout', { method: 'POST', notifySessionExpiry: false });
      setSession({ status: 'anonymous', notice: 'You have signed out.' });
    } catch (failure) {
      setSession({
        status: 'anonymous',
        notice: failure.status === 401 ? 'Your session has ended.' : '',
        error: failure.status !== 401
          ? 'The server did not confirm sign-out. If this is a shared device, clear this site’s data before leaving.'
          : '',
      });
    }
  }

  if (status === 'signing-out' || (!isPublic && status === 'checking')) {
    return (
      <main className="min-vh-100 d-grid align-content-center text-center p-3" role="status">
        {status === 'checking' ? 'Checking your session…' : 'Signing out…'}
      </main>
    );
  }

  if (isPublic || status !== 'active') {
    const authPath = isPublic ? path : SIGN_IN;
    return (
      <Auth key={`${authPath}:${revision}`} path={authPath} credential={credential}
        onSignIn={signedIn} onPasswordSet={passwordSet} notice={notice} error={error} />
    );
  }

  const { account } = context;
  const isOwner = account.role === 'owner';
  const recordRoutes = [TRANSACTIONS_ROUTE, CATEGORIES_ROUTE];
  const reviewer = reviewerCheck?.context === context && reviewerCheck.revision === reviewerRetry
    ? reviewerCheck : null;
  if (reviewer?.allowed) {
    recordRoutes.push(AUDIT_ROUTE);
  }
  const groups = [GENERAL_GROUP, { label: 'Records', routes: recordRoutes }, BUDGET_GROUP];
  if (isOwner) {
    groups.push(OWNER_GROUP);
  }
  const route = path === '/' ? HOME_ROUTE
    : groups.flatMap(({ routes }) => routes).find((item) => item.path === path);
  let content = <PageHeading title="Page not found" description="Choose a page in the menu." />;

  if (route === HOME_ROUTE) {
    content = (
      <Dashboard name={account.name} request={request} month={month}
        onMonthChange={setMonth} revision={recordsRevision} onRecordsChanged={recordsChanged}
        onNavigate={navigate} />
    );
  } else if (route === REPORTS_ROUTE) {
    content = <Reports request={request} month={month} onMonthChange={setMonth}
      revision={recordsRevision} onNavigate={navigate} />;
  } else if (route === STAFF_ROUTE) {
    content = <StaffAccess request={request} />;
  } else if (!month && (route === TRANSACTIONS_ROUTE || route === BUDGETS_ROUTE)) {
    content = (
      <ErrorState title="Reporting month unavailable">
        Business reporting is not configured.
      </ErrorState>
    );
  } else if (route === TRANSACTIONS_ROUTE) {
    content = <Transactions request={request} month={month} onMonthChange={changeTransactionMonth}
      revision={recordsRevision} onRecordsChanged={recordsChanged} />;
  } else if (route === CATEGORIES_ROUTE) {
    content = <Categories request={request} revision={recordsRevision} onRecordsChanged={recordsChanged} />;
  } else if (route === BUDGETS_ROUTE) {
    content = <Budgets request={request} month={month} onMonthChange={setMonth}
      revision={recordsRevision} onRecordsChanged={recordsChanged} />;
  } else if (route === ALERTS_ROUTE) {
    content = <Alerts request={request} revision={recordsRevision} />;
  } else if (route === AUDIT_ROUTE) {
    content = <AuditHistory request={request} revision={recordsRevision} />;
  } else if (path === AUDIT_ROUTE.path) {
    if (!reviewer) {
      content = <LiveStatus><p>Checking audit access…</p></LiveStatus>;
    } else if (reviewer.failed) {
      content = <PageHeading title={AUDIT_ROUTE.title} />;
    } else {
      content = <PageHeading title="Access denied"
        description="Audit history is restricted to approved reviewers." />;
    }
  } else if (path === STAFF_ROUTE.path) {
    content = <PageHeading title="Access denied" description="This page is only for the owner." />;
  }

  return (
    <Workspace key={account.id} groups={groups} route={route} account={account}
      focusRevision={location.focus ? revision : null} onNavigate={navigate} onSignOut={signOut}>
      {reviewer?.failed && (
        <ErrorState title="Could not check audit access" actions={(
          <button type="button" className="btn btn-shell"
            onClick={() => setReviewerRetry((current) => current + 1)}>
            Retry audit access
          </button>
        )}>
          Try again to check whether Audit history is available to your account.
        </ErrorState>
      )}
      <ErrorBoundary key={path} FallbackComponent={RouteError}>{content}</ErrorBoundary>
    </Workspace>
  );
}
