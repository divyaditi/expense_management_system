import { useState } from 'react';
import { Card, EmptyState, PageHeading } from '../../components/Primitives.jsx';
import { ResourceState, useRecordQuery } from '../records/RecordControls.jsx';

const NOTIFICATIONS_URL = '/api/v1/notifications';
const eventTime = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium', timeStyle: 'long', timeZone: 'UTC',
});

export default function Alerts({ request, revision }) {
  const [retry, setRetry] = useState(0);
  const { data, error } = useRecordQuery(request, NOTIFICATIONS_URL, `${revision}:${retry}`);
  const events = data && [...data].sort((first, second) => (
    Date.parse(second.occurred_at) - Date.parse(first.occurred_at)
  ));

  return (
    <>
      <PageHeading eyebrow="Planning" title="Budget alerts"
        description="Shared history of budget thresholds reached. Later corrections change current usage, not these events." />
      <Card title="Alert history">
        <ResourceState data={events} error={error} label="budget alerts"
          onRetry={() => setRetry((current) => current + 1)}>
          {events?.length === 0 && (
            <EmptyState title="No budget alerts yet">
              Warnings and limit alerts appear here when recorded.
            </EmptyState>
          )}
          {events?.length > 0 && (
            <ol className="list-unstyled mb-0">
              {events.map(({ id, scope_label: scopeLabel, month, threshold, occurred_at: occurredAt }) => {
                const reachedLimit = threshold === 100;
                return (
                  <li key={id} className="p-3 border-top text-break">
                    <h3 className="h6">
                      <span aria-hidden="true">{reachedLimit ? '⛔' : '⚠'}</span>{' '}
                      {reachedLimit ? 'Limit reached (100%)' : 'Warning (80%)'}
                    </h3>
                    <p className="mb-1">{scopeLabel} · Reporting month {month}</p>
                    <time className="small" dateTime={occurredAt}>
                      {eventTime.format(new Date(occurredAt))}
                    </time>
                  </li>
                );
              })}
            </ol>
          )}
        </ResourceState>
      </Card>
    </>
  );
}
