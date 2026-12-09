import { useEffect, useRef, useState } from 'react';
import { ErrorState, LiveStatus } from '../../components/Primitives.jsx';

export { ModalDialog as RecordDialog } from '../../components/Primitives.jsx';

export const CATEGORIES_URL = '/api/v1/categories';

export function useRecordQuery(request, url, revision, read = readJson) {
  const [result, setResult] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    read(request, url, controller.signal).then((data) => {
      if (!controller.signal.aborted) {
        setResult({ request, url, revision, data });
      }
    }).catch((error) => {
      if (!controller.signal.aborted) {
        setResult({ request, url, revision, error });
      }
    });
    return () => controller.abort();
  }, [request, url, revision, read]);

  return result?.url === url && result?.revision === revision && result?.request === request
    ? result : {};
}

async function readJson(request, url, signal) {
  return request(url, { signal, cache: 'no-store' });
}

export function ResourceState({ data, error, label, onRetry, children }) {
  if (error) {
    return (
      <ErrorState title={`Could not load ${label}`} actions={(
        <button type="button" className="btn btn-shell" onClick={onRetry}>Try again</button>
      )}>
        Try again to refresh the list.
      </ErrorState>
    );
  }
  if (!data) {
    return <LiveStatus><p className="p-3 mb-0">Loading {label}…</p></LiveStatus>;
  }
  return children;
}

export function FormProblem({ failure, formRef }) {
  const summaryRef = useRef(null);

  useEffect(() => {
    if (!failure) {
      return;
    }
    const field = Array.from(formRef.current.elements)
      .find((control) => failure.fields?.[control.name] && !control.disabled);
    (field ?? summaryRef.current)?.focus();
  }, [failure, formRef]);

  return failure ? (
    <p ref={summaryRef} role="alert" tabIndex={-1} className="field-error">{failure.message}</p>
  ) : null;
}
