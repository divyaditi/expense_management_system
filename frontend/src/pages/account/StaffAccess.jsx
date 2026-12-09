import { useEffect, useRef, useState } from 'react';
import {
  Card, ConfirmationDialog, EmptyState, ErrorState, FormField, LiveStatus,
  PageHeading, ScrollableTable, Status,
} from '../../components/Primitives.jsx';

const STAFF_URL = '/api/v1/admin/staff';
const STAFF_STATUS = {
  pending: { label: 'Pending', tone: 'neutral' },
  active: { label: 'Active', tone: 'success' },
  revoked: { label: 'Revoked', tone: 'error' },
};
const DELIVERY_NOTICE = {
  accepted: 'Invitation created. The email provider accepted the message for sending. Inbox delivery is not confirmed.',
  failed: 'Invitation created, but the email provider did not accept the message.',
  ambiguous: 'Invitation created, but we could not confirm whether the email provider accepted the message. Check with the recipient before taking further action.',
};

function InviteDialog({ request, onClose, onInvited, opener }) {
  const dialogRef = useRef(null);
  const emailRef = useRef(null);
  const errorRef = useRef(null);
  const [fieldError, setFieldError] = useState('');
  const [failure, setFailure] = useState('');
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    dialog.showModal();
    emailRef.current.focus();
    return () => {
      dialog.close();
      opener?.focus();
    };
  }, [opener]);

  useEffect(() => {
    if (fieldError) {
      emailRef.current?.focus();
    } else if (failure) {
      errorRef.current?.focus();
    }
  }, [failure, fieldError]);

  async function invite(event) {
    event.preventDefault();
    if (pending) {
      return;
    }

    const email = new FormData(event.currentTarget).get('email').trim();
    setFieldError('');
    setFailure('');
    if (!/^[^\s@]+@[^\s@]+$/.test(email)) {
      setFieldError('Enter a valid email address.');
      emailRef.current.focus();
      return;
    }

    setPending(true);
    try {
      const { delivery_status: deliveryStatus } = await request('/api/v1/admin/invitations', {
        method: 'POST', json: { email },
      });
      onInvited(deliveryStatus);
    } catch (issue) {
      if (issue.status === 409) {
        setFieldError('This email already has an account or invitation.');
      } else if (issue.status === 422) {
        setFieldError('Enter a valid email address.');
      } else {
        setFailure('Could not confirm the invitation. Check the staff list before trying again.');
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <dialog ref={dialogRef} className="confirmation-dialog" aria-labelledby="invite-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!pending) {
          onClose();
        }
      }}>
      <h2 id="invite-title">Invite staff</h2>
      <p>Send an invitation so a staff member can set up their own account.</p>
      {failure && <div className="error-state" role="alert" ref={errorRef} tabIndex={-1}>{failure}</div>}
      <form noValidate onSubmit={invite} aria-busy={pending}>
        <FormField label="Email" name="email" type="email" required maxLength={254}
          autoComplete="email" ref={emailRef} error={fieldError} readOnly={pending} />
        <div className="dialog-actions">
          <button type="button" className="btn btn-shell" onClick={onClose} disabled={pending}>
            Cancel
          </button>
          <button type="submit" className="btn btn-teal" aria-disabled={pending}>
            {pending ? 'Sending…' : 'Send invitation'}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export default function StaffAccess({ request }) {
  const inviteRef = useRef(null);
  const [inviteOpener, setInviteOpener] = useState(null);
  const [target, setTarget] = useState(null);
  const [revoking, setRevoking] = useState(false);
  const [feedback, setFeedback] = useState(null);
  const [revision, setRevision] = useState(0);
  const [list, setList] = useState(null);
  const current = list?.revision === revision ? list : null;
  const { rows, error } = current ?? {};
  const denied = error?.status === 403;

  useEffect(() => {
    const controller = new AbortController();
    request(STAFF_URL, { signal: controller.signal, cache: 'no-store' }).then((result) => {
      if (!Array.isArray(result)) {
        throw new Error('Staff list is unavailable.');
      }
      if (!controller.signal.aborted) {
        setList({ revision, rows: result });
      }
    }).catch((issue) => {
      if (!controller.signal.aborted) {
        setList({ revision, error: issue });
      }
    });
    return () => controller.abort();
  }, [request, revision]);

  function refresh() {
    setRevision((previous) => previous + 1);
  }

  function invited(deliveryStatus) {
    setInviteOpener(null);
    setFeedback({
      message: Object.hasOwn(DELIVERY_NOTICE, deliveryStatus)
        ? DELIVERY_NOTICE[deliveryStatus] : DELIVERY_NOTICE.ambiguous,
      warning: deliveryStatus !== 'accepted',
    });
    refresh();
  }

  async function revoke() {
    const { id } = target;
    setTarget(null);
    setFeedback(null);
    setRevoking(true);
    try {
      await request(`${STAFF_URL}/${encodeURIComponent(id)}/revoke`, { method: 'POST' });
      inviteRef.current?.focus();
      setFeedback({ message: 'Staff access revoked. Existing sessions can no longer access the workspace.' });
      refresh();
    } catch {
      setFeedback({ message: 'Could not confirm that access was revoked. Refresh the staff list and try again.', warning: true });
    } finally {
      setRevoking(false);
    }
  }

  return (
    <>
      <PageHeading eyebrow="Administration" title="Staff access"
        description="Invite staff and manage who can access this workspace."
        actions={!denied && (
          <div className="d-flex flex-wrap gap-2">
            <button type="button" className="btn btn-shell" aria-disabled={!current || revoking}
              onClick={() => { if (current && !revoking) { refresh(); } }}>
              Refresh staff list
            </button>
            <button type="button" className="btn btn-teal" ref={inviteRef} aria-disabled={revoking}
              onClick={(event) => {
                if (!revoking) {
                  setFeedback(null);
                  setInviteOpener(event.currentTarget);
                }
              }}>
              Invite staff
            </button>
          </div>
        )} />
      {revoking && <LiveStatus>Revoking staff access…</LiveStatus>}
      {feedback && (
        <p className={feedback.warning ? 'alert alert-warning' : 'alert alert-success'}
          role={feedback.warning ? 'alert' : 'status'}>{feedback.message}</p>
      )}
      {error && (
        <ErrorState title={denied ? 'Access denied' : 'Could not load staff'}
          actions={!denied && (
            <button type="button" className="btn btn-shell mt-2" onClick={refresh}>Try again</button>
          )}>
          {denied ? 'Only the owner can manage staff access.' : 'Try loading the staff list again.'}
        </ErrorState>
      )}
      {!current && <LiveStatus>Loading staff…</LiveStatus>}
      {rows && (
        <Card title="Staff accounts">
          {rows.length ? (
            <ScrollableTable label="Staff accounts and access status">
              <thead>
                <tr>
                  <th scope="col">Account</th><th scope="col">Role</th>
                  <th scope="col">Status</th><th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((account) => {
                  const { id, name, email, status } = account;
                  const { label, tone } = STAFF_STATUS[status];
                  return (
                    <tr key={id}>
                      <th scope="row">
                        {name && name !== email && <span className="d-block">{name}</span>}
                        <span>{email}</span>
                      </th>
                      <td>Staff</td>
                      <td><Status tone={tone}>{label}</Status></td>
                      <td>{status === 'revoked' ? '—' : (
                        <button type="button" className="btn btn-shell"
                          aria-label={`Revoke access for ${email}`} aria-disabled={revoking}
                          onClick={() => { if (!revoking) { setTarget(account); } }}>
                          Revoke access
                        </button>
                      )}</td>
                    </tr>
                  );
                })}
              </tbody>
            </ScrollableTable>
          ) : <EmptyState title="No staff yet">Invite a staff member to give them access.</EmptyState>}
        </Card>
      )}
      {inviteOpener && !denied && (
        <InviteDialog request={request} opener={inviteOpener} onInvited={invited}
          onClose={() => setInviteOpener(null)} />
      )}
      <ConfirmationDialog open={Boolean(target)} title="Revoke staff access?"
        description={`This ends access for ${target?.email ?? 'this account'}, including any signed-in sessions and pending invitation.`}
        confirmLabel="Revoke access" fallbackFocusRef={inviteRef}
        onConfirm={revoke} onCancel={() => setTarget(null)} />
    </>
  );
}
