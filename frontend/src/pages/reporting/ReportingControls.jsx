import { useEffect, useRef } from 'react';
import { Card, ErrorState, LiveStatus } from '../../components/Primitives.jsx';

export async function readMonth(request, url, signal) {
  const result = await request(url, { signal, cache: 'no-store' });
  if (result?.month !== url.split('/').at(-1) || !Array.isArray(result.category_spending)) {
    throw new Error('Invalid reporting response.');
  }
  return result;
}

export function moneyUnits(amount) {
  return BigInt(amount.replace('.', ''));
}

export function sharePoints(amount, total) {
  return total === 0n ? 0n : (amount * 10000n + total / 2n) / total;
}

export function shareLabel(points) {
  return `${points / 100n}.${String(points % 100n).padStart(2, '0')}%`;
}

export function TotalCard({ title, value, detail }) {
  return (
    <Card title={title}>
      <div className="p-3 text-break">
        <p className="fs-4 fw-semibold mb-0">{value}</p>
        {detail && <p className="small mb-0 mt-1">{detail}</p>}
      </div>
    </Card>
  );
}

export function ReportingResource({ data, error, label, onRetry, children }) {
  const statusRef = useRef(null);
  const retryRef = useRef(null);

  useEffect(() => {
    if (error && document.activeElement === statusRef.current) {
      retryRef.current?.focus();
    }
  }, [error]);

  return (
    <div ref={statusRef} tabIndex={-1}>
      <LiveStatus>
        {!data && !error && <p className="p-3 mb-0">Loading {label}…</p>}
        {data && <span className="visually-hidden">Loaded {label}.</span>}
      </LiveStatus>
      {error && (
        <ErrorState title={`Could not load ${label}`} actions={(
          <button ref={retryRef} type="button" className="btn btn-shell" onClick={() => {
            statusRef.current?.focus();
            onRetry();
          }}>Try again</button>
        )}>Try again to refresh the figures.</ErrorState>
      )}
      {data && children}
    </div>
  );
}

export function ReportingLink({ to, onNavigate, children }) {
  return (
    <a className="btn btn-shell" href={to} onClick={(event) => {
      if (event.button === 0 && !event.metaKey && !event.ctrlKey
        && !event.shiftKey && !event.altKey) {
        event.preventDefault();
        onNavigate(to);

      }
    }}>{children}</a>
  );
}
