import { fireEvent, render, screen, within } from '@testing-library/react';
import { useRef, useState } from 'react';
import { ConfirmationDialog, FormField, ScrollableTable } from './Primitives.jsx';

function DialogExample({ removeOnConfirm = false }) {
  const [open, setOpen] = useState(false);
  const [removed, setRemoved] = useState(false);
  const listHeadingRef = useRef(null);
  const close = () => setOpen(false);

  function confirm() {
    if (removeOnConfirm) {
      setRemoved(true);
    }
    close();
  }

  return (
    <>
      <h2 ref={listHeadingRef} tabIndex={-1}>Drafts</h2>
      {!removed && <button type="button" onClick={() => setOpen(true)}>Remove draft</button>}
      <ConfirmationDialog
        open={open}
        title="Remove draft?"
        description="The draft will be discarded."
        confirmLabel="Remove"
        onCancel={close}
        onConfirm={confirm}
        fallbackFocusRef={listHeadingRef}
      />
    </>
  );
}

/** Run 4d2511bff8734343aefca8b7f910b4a3, TASK-002, AC-002: dialog keyboard focus and return. */
test('the dialog wraps tab focus and restores the trigger after native Escape cancellation', () => {
  const { container } = render(<DialogExample />);
  const dialog = container.querySelector('dialog');
  dialog.showModal = () => dialog.setAttribute('open', '');
  dialog.close = () => dialog.removeAttribute('open');

  const trigger = screen.getByRole('button', { name: 'Remove draft' });
  trigger.focus();
  fireEvent.click(trigger);

  const modal = within(screen.getByRole('dialog', { name: 'Remove draft?' }));
  const cancel = modal.getByRole('button', { name: 'Cancel' });
  const confirm = modal.getByRole('button', { name: 'Remove' });
  expect(document.activeElement).toBe(cancel);

  fireEvent.keyDown(cancel, { key: 'Tab', shiftKey: true });
  expect(document.activeElement).toBe(confirm);
  fireEvent.keyDown(confirm, { key: 'Tab' });
  expect(document.activeElement).toBe(cancel);

  fireEvent(dialog, new Event('cancel', { cancelable: true }));
  expect(dialog.open).toBe(false);
  expect(document.activeElement).toBe(trigger);
});

/** Run 4d2511bff8734343aefca8b7f910b4a3, TASK-002, AC-002: focus after removing the opener. */
test('confirming a removal focuses the supplied fallback after the opener is removed', () => {
  const { container } = render(<DialogExample removeOnConfirm />);
  const dialog = container.querySelector('dialog');
  dialog.showModal = () => dialog.setAttribute('open', '');
  dialog.close = () => dialog.removeAttribute('open');

  const trigger = screen.getByRole('button', { name: 'Remove draft' });
  trigger.focus();
  fireEvent.click(trigger);
  const confirm = screen.getByRole('button', { name: 'Remove' });
  confirm.focus();
  fireEvent.click(confirm);

  expect(dialog.open).toBe(false);
  expect(trigger.isConnected).toBe(false);
  expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Drafts' }));
});

/** Run 4d2511bff8734343aefca8b7f910b4a3, TASK-002, AC-002: focus and associated field errors. */
test('the field exposes its error and the table scroll region is keyboard focusable', () => {
  render(
    <>
      <FormField
        label="Reference"
        hint="Use the receipt ID."
        error="A reference is required."
        aria-invalid={false}
      />
      <ScrollableTable label="Workspace configuration">
        <tbody><tr><td>Not configured</td></tr></tbody>
      </ScrollableTable>
    </>,
  );

  const input = screen.getByRole('textbox', {
    name: 'Reference',
    description: 'Use the receipt ID. A reference is required.',
  });
  expect(input.getAttribute('aria-invalid')).toBe('true');

  const region = screen.getByRole('region', { name: 'Workspace configuration' });
  expect(region.tabIndex).toBe(0);
  region.focus();
  expect(document.activeElement).toBe(region);
});

/** Run 4d2511bff8734343aefca8b7f910b4a3, TASK-002, AC-002: external field validity and errors. */
test('the field preserves form-level invalidity and its external description', () => {
  render(
    <>
      <FormField label="Reference" aria-invalid="true" aria-describedby="form-error" />
      <p id="form-error">This reference is already in use.</p>
    </>,
  );

  const input = screen.getByRole('textbox', {
    name: 'Reference',
    description: 'This reference is already in use.',
  });
  expect(input.getAttribute('aria-invalid')).toBe('true');
});
