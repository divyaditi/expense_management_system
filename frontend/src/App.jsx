import { useEffect, useMemo, useState } from 'react';
import { flushSync } from 'react-dom';
import { ErrorBoundary } from 'react-error-boundary';
import { createApiClient, getSession } from './api/client.js';
import { ErrorState, PageHeading } from './components/Primitives.jsx';
import Workspace from './components/Workspace.jsx';
import Auth from './pages/account/Auth.jsx';
import StaffAccess from './pages/account/StaffAccess.jsx';
import { readBrowserRoute } from './routes.js';

const SIGN_IN = '/sign-in';
const PUBLIC_ROUTES = new Set([SIGN_IN, '/accept-invitation', '/request-reset', '/reset']);
const HOME_ROUTE = { path: '/', title: 'Overview' };
const STAFF_ROUTE = { path: '/staff', title: 'Staff access' };
const GENERAL_GROUP = { label: 'General', routes: [HOME_ROUTE] };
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
  const isPublic = PUBLIC_ROUTES.has(path);
  const { status, context, notice, error } = session;
  const request = useMemo(() => createApiClient({
    getCsrfToken: () => context?.csrf_token,
    onSessionExpired: () => setSession((current) => (
      current.context === context
        ? { status: 'anonymous', notice: 'Your session ended. Please sign in again.' }
        : current
    )),
  }), [context]);

  useEffect(() => {
    function handleLocationChange(event) {
      if (event.type === 'hashchange' && event.newURL !== window.location.href) {
        return;
      }
      const next = readBrowserRoute();
      setLocation((current) => (
        current.path === next.path && current.credential === next.credential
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
    setLocation((current) => ({ path: nextPath, credential: null, revision: current.revision + 1 }));
  }

  function signedIn(result) {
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
  const groups = isOwner ? [GENERAL_GROUP, OWNER_GROUP] : [GENERAL_GROUP];
  const route = groups.flatMap(({ routes }) => routes).find((item) => item.path === path);
  let content = <PageHeading title="Page not found" description="Choose a page in the menu." />;

  if (route === HOME_ROUTE) {
    content = (
      <PageHeading eyebrow="Finance workspace" title={HOME_ROUTE.title}
        description={`Welcome, ${account.name}.`} />
    );
  } else if (route === STAFF_ROUTE) {
    content = <StaffAccess request={request} />;
  } else if (path === STAFF_ROUTE.path) {
    content = <PageHeading title="Access denied" description="This page is only for the owner." />;
  }

  return (
    <Workspace key={account.id} groups={groups} route={route} account={account} onSignOut={signOut}>
      <ErrorBoundary key={path} FallbackComponent={RouteError}>{content}</ErrorBoundary>
    </Workspace>
  );
}
