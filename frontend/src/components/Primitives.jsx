import { useEffect, useId, useRef } from 'react';

export function PageHeading({ eyebrow, title, description, actions }) {
  return (
    <header className="page-heading">
      <div>
        {eyebrow && <p className="eyebrow">{eyebrow}</p>}
        <h1>{title}</h1>
        {description && <p className="page-description">{description}</p>}
      </div>
      {actions && <div className="heading-actions">{actions}</div>}
    </header>
  );
}

export function Card({ title, children }) {
  const titleId = useId();

  return (
    <section className="surface" aria-labelledby={title ? titleId : undefined}>
      {title && <header className="surface-header"><h2 id={titleId}>{title}</h2></header>}
      {children}
    </section>
  );
}

export function FormField({ label, hint, error, id, ...inputProps }) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const descriptionIds = [
    inputProps['aria-describedby'],
    hint && `${inputId}-hint`,
    error && `${inputId}-error`,
  ].filter(Boolean).join(' ');

  return (
    <div className="mb-3">
      <label className="form-label" htmlFor={inputId}>{label}</label>
      <input
        {...inputProps}
        id={inputId}
        className={`form-control${error ? ' is-invalid' : ''}`}
        aria-invalid={error ? true : inputProps['aria-invalid']}
        aria-describedby={descriptionIds || undefined}
      />
      {hint && <div className="form-text" id={`${inputId}-hint`}>{hint}</div>}
      <div className="field-error" id={`${inputId}-error`} aria-live="polite">{error}</div>
    </div>
  );
}

export function Status({ tone = 'neutral', children }) {
  return (
    <span className={`status-label status-${tone}`}>
      <span className="status-dot" aria-hidden="true" />
      {children}
    </span>
  );
}

export function LiveStatus({ children }) {
  return <div role="status" aria-atomic="true">{children}</div>;
}

export function EmptyState({ title, children, actions }) {
  return (
    <div className="empty-state">
      <div className="empty-symbol" aria-hidden="true">
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor"
          strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z M9 8h6 M9 12h6" />
        </svg>
      </div>
      <h3>{title}</h3>
      <p>{children}</p>
      {actions}
    </div>
  );
}

export function ErrorState({ title, children, actions }) {
  return (
    <div className="error-state">
      <div role="alert"><strong>{title}</strong><p>{children}</p></div>
      {actions}
    </div>
  );
}

export function ScrollableTable({ label, children }) {
  const captionId = useId();

  return (
    <div className="table-scroll" role="region" aria-labelledby={captionId} tabIndex={0}>
      <table className="table align-middle mb-0">
        <caption id={captionId} className="visually-hidden">{label}</caption>
        {children}
      </table>
    </div>
  );
}

export function ModalDialog({
  open = true, title, description, initialField, fallbackRef, pending, onClose, children,
}) {
  const dialogRef = useRef(null);
  const titleId = useId();
  const descriptionId = useId();

  useEffect(() => {
    if (!open) {
      return undefined;
    }
    const dialog = dialogRef.current;
    const trigger = document.activeElement;
    const fallback = fallbackRef?.current;
    dialog.showModal();
    if (initialField) {
      dialog.querySelector(`[name="${initialField}"]`)?.focus();
    }
    return () => {
      dialog.close();
      if (trigger instanceof HTMLElement && trigger !== document.body && trigger.isConnected) {
        trigger.focus();
      }
      if (document.activeElement !== trigger || trigger === document.body) {
        fallback?.focus();
      }
    };
  }, [open, fallbackRef, initialField]);

  function wrapTab(event) {
    if (event.key !== 'Tab') {
      return;
    }
    const controls = Array.from(event.currentTarget.querySelectorAll(
      'button, input, select, textarea, a[href], [tabindex]',
    )).filter((control) => (
      control.tabIndex >= 0 && !control.matches(':disabled, input[type="hidden"]')
      && !control.closest('[hidden], [inert]')
    ));
    const boundary = event.shiftKey ? controls[0] : controls.at(-1);
    if (document.activeElement === boundary || !controls.includes(document.activeElement)) {
      event.preventDefault();
      const destination = event.shiftKey ? controls.at(-1) : controls[0];
      destination?.focus();
    }
  }

  return (
    <dialog ref={dialogRef} className="confirmation-dialog" aria-labelledby={titleId}
      aria-describedby={description ? descriptionId : undefined}
      onKeyDown={wrapTab} onCancel={(event) => {
        event.preventDefault();
        if (!pending) {
          onClose();
        }
      }}>
      <h2 id={titleId}>{title}</h2>
      {description && <p id={descriptionId}>{description}</p>}
      {children}
    </dialog>
  );
}

export function ConfirmationDialog({
  open = false, title, description, confirmLabel = 'Confirm', onConfirm, onCancel, fallbackFocusRef,
}) {
  return (
    <ModalDialog open={open} title={title} description={description} initialField="cancel"
      fallbackRef={fallbackFocusRef} onClose={onCancel}>
      <div className="dialog-actions">
        <button type="button" name="cancel" className="btn btn-shell" onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className="btn btn-teal" onClick={onConfirm}>
          {confirmLabel}
        </button>
      </div>
    </ModalDialog>
  );
}
