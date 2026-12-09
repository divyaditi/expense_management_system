import { useRef, useState } from 'react';
import {
  Card, EmptyState, PageHeading, ScrollableTable,
} from '../../components/Primitives.jsx';
import { RecordDialog, ResourceState, useRecordQuery } from './RecordControls.jsx';

export const AUDIT_URL = '/api/v1/transaction-audit';

async function readAudit(request, url, signal) {
  const response = await request(url, { signal, cache: 'no-store', rawResponse: true });
  return { events: await response.json(), nextCursor: response.headers.get('X-Next-Cursor') };
}

function Snapshot({ title, snapshot }) {
  const fields = [
    ['Date', snapshot.transaction_date],
    ['Type', snapshot.type],
    ['Category', snapshot.category_name ?? snapshot.category_id],
    ['Amount', snapshot.amount],
    ['Description', snapshot.description],
    ['Version', snapshot.version],
  ];
  return (
    <section className="border rounded p-3 h-100">
      <h3 className="h6">{title}</h3>
      <dl className="mb-0">
        {fields.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt><dd className="text-break">{value ?? '—'}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function AuditDialog({ event, onClose, fallbackRef }) {
  return (
    <RecordDialog title="Transaction changes" initialField="close" onClose={onClose}
      fallbackRef={fallbackRef}>
      <p className="text-break">Transaction {event.transaction_id}</p>
      {event.operation === 'delete' ? (
        <>
          <p>
            The deletion removed this transaction from active totals. Deleted values are retained
            subject to the applicable audit retention policy.
          </p>
          <Snapshot title="Deleted values" snapshot={event.before} />
        </>
      ) : (
        <div className="row g-2">
          <div className="col-12 col-sm-6"><Snapshot title="Before" snapshot={event.before} /></div>
          <div className="col-12 col-sm-6"><Snapshot title="After" snapshot={event.after} /></div>
        </div>
      )}
      <div className="dialog-actions mt-3">
        <button type="button" className="btn btn-shell" name="close" onClick={onClose}>Close</button>
      </div>
    </RecordDialog>
  );
}

export default function AuditHistory({ request, revision }) {
  const [cursors, setCursors] = useState([]);
  const [retry, setRetry] = useState(0);
  const [selected, setSelected] = useState(null);
  const fallbackRef = useRef(null);
  const cursor = cursors.at(-1);
  const url = cursor ? `${AUDIT_URL}?cursor=${encodeURIComponent(cursor)}` : AUDIT_URL;
  const audit = useRecordQuery(request, url, `${revision}:${retry}`, readAudit);
  const { events, nextCursor } = audit.data ?? {};
  const selectedEvent = events?.find(({ id }) => id === selected);

  if (audit.error?.status === 403) {
    return <PageHeading title="Access denied" description="Audit history is restricted to approved reviewers." />;
  }

  return (
    <>
      <PageHeading eyebrow="Financial records" title="Audit history"
        description="Review recorded edits and deletions to transactions." />
      <div ref={fallbackRef} tabIndex={-1}>
        <Card title="Transaction activity">
          <ResourceState {...audit} label="audit history" onRetry={() => setRetry((value) => value + 1)}>
            {events?.length === 0 ? (
              <EmptyState title="No audit events">Transaction edits and deletions will appear here.</EmptyState>
            ) : (
              <ScrollableTable label="Transaction activity">
                <thead><tr>
                  <th scope="col">Time</th><th scope="col">Actor</th><th scope="col">Action</th>
                  <th scope="col">Transaction</th><th scope="col">Details</th>
                </tr></thead>
                <tbody>{events?.map((event) => (
                  <tr key={event.id}>
                    <td><time dateTime={event.occurred_at}>
                      {new Date(event.occurred_at).toLocaleString()}
                    </time></td>
                    <td>{event.actor_name}</td><td>{event.operation === 'delete' ? 'Deleted' : 'Edited'}</td>
                    <td>{event.transaction_id}</td>
                    <td><button type="button" className="btn btn-shell" onClick={() => setSelected(event.id)}>
                      View changes<span className="visually-hidden"> for {event.transaction_id}</span>
                    </button></td>
                  </tr>
                ))}</tbody>
              </ScrollableTable>
            )}
          </ResourceState>
        </Card>
      </div>
      {(cursors.length > 0 || nextCursor) && (
        <nav className="d-flex gap-2 mt-3" aria-label="Audit pages">
          <button type="button" className="btn btn-shell" disabled={!cursors.length}
            onClick={() => setCursors((current) => current.slice(0, -1))}>Newer events</button>
          <button type="button" className="btn btn-shell" disabled={!nextCursor}
            onClick={() => setCursors((current) => [...current, nextCursor])}>Older events</button>
        </nav>
      )}
      {selectedEvent && <AuditDialog event={selectedEvent} fallbackRef={fallbackRef}
        onClose={() => setSelected(null)} />}
    </>
  );
}
