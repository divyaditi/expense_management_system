import { useEffect, useRef, useState } from 'react';

function BrandMark() {
  return (
    <span className="brand-mark" aria-hidden="true">
      <svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
        <path d="M4 5h16v14H4z M8 15l3-3 2 2 3-4" />
      </svg>
    </span>
  );
}

function NavigationIcon({ path }) {
  let shape = <path d="M3 3h5v5H3z M12 3h5v5h-5z M3 12h5v5H3z M12 12h5v5h-5z" />;
  if (path === '/budgets') {
    shape = <path d="M3 3v14h14 M7 13v-3 M11 13V7 M15 13V4" />;
  } else if (path === '/alerts') {
    shape = <path d="M7.5 16a2.5 2.5 0 0 0 5 0 M4 13h12l-2-3V7a4 4 0 0 0-8 0v3z" />;
  } else if (path === '/reports') {
    shape = <path d="M5 2.5h7l3 3v12H5z M8 8h4 M8 11h4 M8 14h4" />;
  }
  return <svg aria-hidden="true" width="17" height="17" viewBox="0 0 20 20"
    fill="none" stroke="currentColor" strokeWidth="1.4">{shape}</svg>;
}

export default function Workspace({
  groups, route, currency, account, focusRevision = null, onNavigate, onSignOut, children,
}) {
  const [theme, setTheme] = useState('light');
  const mainRef = useRef(null);
  const darkMode = theme === 'dark';

  useEffect(() => {
    if (focusRevision !== null) {
      mainRef.current?.focus();
    }
  }, [focusRevision]);

  useEffect(() => {
    const root = document.documentElement;
    const previous = root.getAttribute('data-bs-theme');
    root.setAttribute('data-bs-theme', theme);

    return () => {
      if (previous === null) {
        root.removeAttribute('data-bs-theme');
      } else {
        root.setAttribute('data-bs-theme', previous);
      }
    };
  }, [theme]);

  return (
    <div className="workspace">
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <aside className="workspace-rail">
        <div className="workspace-brand">
          <BrandMark />
          <span><strong>Smart Expense</strong><small>Management</small></span>
        </div>
        <nav aria-label="Workspace" className="workspace-nav">
          {groups.map(({ label, routes }) => (
            <div className="nav-group" key={label}>
              <p className="nav-label">{label}</p>
              <ul>
                {routes.map(({ path, title }) => (
                  <li key={path}>
                    <a href={path} aria-current={path === route?.path ? 'page' : undefined}
                      onClick={(event) => {
                        if (event.button === 0 && !event.metaKey && !event.ctrlKey
                          && !event.shiftKey && !event.altKey && onNavigate) {
                          event.preventDefault();
                          onNavigate(path);

                        }
                      }}>
                      <NavigationIcon path={path} />
                      {title}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        <footer className="rail-footer">
          <span className="currency-mark" aria-hidden="true">¤</span>
          <span><small>Business currency</small><strong>{currency ?? 'See Transactions'}</strong></span>
        </footer>
      </aside>
      <div className="workspace-body">
        <header className="top-bar">
          <nav aria-label="Breadcrumb">
            <ol>
              <li>Workspace</li>
              <li aria-hidden="true">/</li>
              <li aria-current="page">{route?.title ?? 'Page not found'}</li>
            </ol>
          </nav>
          <div className="d-flex align-items-center flex-wrap gap-2">
            <button
              type="button"
              className="btn btn-shell theme-toggle"
              aria-pressed={darkMode}
              onClick={() => setTheme(darkMode ? 'light' : 'dark')}
            >
              <svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24"
                fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round">
                <path d="M20.5 15A8.7 8.7 0 0 1 9 3.5 8.8 8.8 0 1 0 20.5 15Z" />
              </svg>
              Dark mode
            </button>
            <span className="small text-break">{account.name}</span>
            <button type="button" className="btn btn-shell" onClick={onSignOut}>Sign out</button>
          </div>
        </header>
        <main ref={mainRef} id="main-content" className="main-content" tabIndex={-1}>
          {children}
        </main>
      </div>
    </div>
  );
}
