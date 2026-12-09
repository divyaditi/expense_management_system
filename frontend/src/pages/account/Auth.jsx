import { useEffect, useRef, useState } from 'react';
import { getPasswordMinimum, submitAuth } from '../../api/client.js';
import { Card, FormField, PageHeading } from '../../components/Primitives.jsx';

const SCREENS = {
  '/sign-in': {
    title: 'Sign in', action: '/login', description: 'Sign in to your finance workspace.',
  },
  '/accept-invitation': {
    title: 'Accept invitation', action: '/accept-invitation',
    description: 'Enter your name and choose a password to activate your staff account.',
    success: 'Invitation accepted. Sign in with your invited email and new password.',
    linkError: 'This invitation link is invalid, expired, or already used.',
    recovery: 'Ask the owner for help with your invitation.',
  },
  '/request-reset': {
    title: 'Reset your password', action: '/request-reset',
    description: 'Enter your account email to request a reset link.',
    success: 'If the account is eligible, a reset link may be sent.',
  },
  '/reset': {
    title: 'Choose a new password', action: '/reset',
    description: 'Enter the new password for your account.',
    success: 'Password updated. Sign in with your new password.',
    linkError: 'This reset link is invalid, expired, or already used.',
    recovery: <a href="/request-reset">Request a new reset link</a>,
  },
};

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+$/;
const CREDENTIAL_PATTERN = /^[A-Za-z0-9_-]{43}$/;

export default function Auth({ path, credential, onSignIn, onPasswordSet, notice, error }) {
  const screen = SCREENS[path];
  const isSignIn = path === '/sign-in';
  const isInvite = path === '/accept-invitation';
  const isRecovery = path === '/request-reset';
  const isRedemption = Boolean(screen.linkError);
  const invalidLink = isRedemption && !CREDENTIAL_PATTERN.test(credential ?? '');
  const formRef = useRef(null);
  const feedbackRef = useRef(null);
  const submission = useRef(null);
  const [pending, setPending] = useState(false);
  const [passwordHint, setPasswordHint] = useState('Loading password requirements…');
  const [fieldErrors, setFieldErrors] = useState({});
  const [failure, setFailure] = useState(error ?? '');
  const [requested, setRequested] = useState(false);

  useEffect(() => {
    if (!isRedemption || invalidLink) {
      return undefined;
    }
    const controller = new AbortController();
    getPasswordMinimum(controller.signal).then((minimum) => {
      if (!controller.signal.aborted) {
        setPasswordHint(`Use at least ${minimum} characters.`);
      }
    }).catch(() => {
      if (!controller.signal.aborted) {
        setPasswordHint('Password requirements could not be loaded.');
      }
    });
    return () => controller.abort();
  }, [isRedemption, invalidLink]);

  useEffect(() => () => submission.current?.abort(), []);

  useEffect(() => {
    if (invalidLink || failure || requested) {
      feedbackRef.current?.focus();
    } else {
      const form = formRef.current;
      const fieldName = Object.keys(fieldErrors)[0];
      const field = fieldName ? form?.elements.namedItem(fieldName) : form?.querySelector('input');
      field?.focus();
    }
  }, [failure, fieldErrors, invalidLink, requested]);

  async function submit(event) {
    event.preventDefault();
    if (pending || invalidLink) {
      return;
    }

    const form = new FormData(event.currentTarget);
    const email = form.get('email')?.trim();
    const name = form.get('name')?.trim();
    const password = form.get('password');
    const invalid = {};
    if (!isRedemption && !EMAIL_PATTERN.test(email)) {
      invalid.email = 'Enter a valid email address.';
    }
    if (isInvite && !name) {
      invalid.name = 'Enter your name.';
    }
    if (!isRecovery && !password) {
      invalid.password = 'Enter a password.';
    }
    setFailure('');
    setFieldErrors(invalid);
    if (Object.keys(invalid).length) {
      return;
    }

    let payload = { email };
    if (isSignIn) {
      payload = { email, password };
    } else if (isRedemption) {
      payload = { credential, new_password: password, ...(isInvite ? { name } : {}) };
    }

    setPending(true);
    const controller = new AbortController();
    submission.current = controller;
    try {
      const result = await submitAuth(screen.action, payload, controller.signal);
      if (controller.signal.aborted) {
        return;
      }
      if (isSignIn) {
        onSignIn(result);
      } else if (isRecovery) {
        setRequested(true);
      } else {
        onPasswordSet(screen.success);
      }
    } catch (issue) {
      if (controller.signal.aborted) {
        return;
      }
      if (isSignIn && (issue.status === 401 || issue.status === 422)) {
        setFailure('Email or password is incorrect.');
      } else if (isRedemption && issue.status === 422 && issue.code === 'password_too_short') {
        setFieldErrors({ password: issue.message });
      } else if (isRedemption && issue.status === 422) {
        setFailure(screen.linkError);
      } else {
        setFailure('Could not complete the request. Please try again.');
      }
    } finally {
      if (!controller.signal.aborted) {
        setPending(false);
      }
    }
  }

  const message = invalidLink ? screen.linkError : failure;
  return (
    <main className="min-vh-100 d-grid align-content-center justify-content-center p-3">
      <div className="w-100" style={{ maxWidth: '28rem', minWidth: 'min(26rem, calc(100vw - 2rem))' }}>
        <Card>
          <div className="p-4 p-sm-5">
            <PageHeading eyebrow="Smart Expense Management" title={screen.title}
              description={screen.description} />
            {message && (
              <div className="error-state" role="alert" ref={feedbackRef} tabIndex={-1}>
                {message}
                {isRedemption && <p>{screen.recovery}</p>}
              </div>
            )}
            {((notice && isSignIn) || requested) && (
              <p role="status" ref={requested ? feedbackRef : undefined} tabIndex={-1}>
                {requested ? screen.success : notice}
              </p>
            )}
            {!invalidLink && !requested && (
              <form noValidate onSubmit={submit} ref={formRef} aria-busy={pending}>
                {!isRedemption && (
                  <FormField label="Email" name="email" type="email" required maxLength={254}
                    autoComplete={isSignIn ? 'username' : 'email'} error={fieldErrors.email}
                    readOnly={pending} />
                )}
                {isInvite && (
                  <FormField label="Name" name="name" required autoComplete="name" maxLength={255}
                    error={fieldErrors.name} readOnly={pending} />
                )}
                {!isRecovery && (
                  <FormField label={isSignIn ? 'Password' : 'New password'} name="password"
                    type="password" autoComplete={isSignIn ? 'current-password' : 'new-password'}
                    required maxLength={4096} error={fieldErrors.password} readOnly={pending}
                    hint={isRedemption ? passwordHint : undefined} />
                )}
                <button type="submit" className="btn btn-teal w-100" aria-disabled={pending}>
                  {pending ? 'Submitting…' : (isRecovery ? 'Request reset link' : screen.title)}
                </button>
              </form>
            )}
            <p className="mt-3 mb-0 text-center">
              {isSignIn ? <a href="/request-reset">Forgot your password?</a>
                : <a href="/sign-in">Back to sign in</a>}
            </p>
          </div>
        </Card>
      </div>
    </main>
  );
}
