import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import 'bootstrap/dist/css/bootstrap.min.css';
import '../../../frontend/src/styles.css';
import { ConfirmationDialog, FormField } from '../../../frontend/src/components/Primitives.jsx';

const options = new URLSearchParams(location.search);

function FieldPreview() {
  const [value, setValue] = useState('');
  const [error, setError] = useState('');

  return (
    <form onSubmit={event => {
      event.preventDefault();
      setError(value.trim() ? '' : options.get('field_error'));
    }}>
      <FormField label={options.get('field_label')} hint={options.get('field_hint')}
        error={error} value={value} onChange={event => setValue(event.target.value)} />
      <button className="btn btn-teal" type="submit">Save reference</button>
    </form>
  );
}

function ConfirmationPreview() {
  const [open, setOpen] = useState(false);
  const [showTrigger, setShowTrigger] = useState(true);
  const [confirmed, setConfirmed] = useState(false);
  const fallback = useRef(null);

  useEffect(() => {
    const removeTrigger = () => setShowTrigger(false);
    window.addEventListener('shared-controls:remove-opener', removeTrigger);
    return () => window.removeEventListener('shared-controls:remove-opener', removeTrigger);
  }, []);

  return (
    <>
      {showTrigger && <button type="button" onClick={() => setOpen(true)}>{options.get('opening_control_label')}</button>}
      <button type="button" ref={fallback}>{options.get('fallback_focus_label')}</button>
      <p>{confirmed ? 'Changes discarded' : 'No changes discarded'}</p>
      <ConfirmationDialog open={open} title={options.get('dialog_title')}
        description={options.get('dialog_description')} fallbackFocusRef={fallback}
        onCancel={() => setOpen(false)} onConfirm={() => { setConfirmed(true); setOpen(false); }} />
    </>
  );
}

createRoot(document.getElementById('root')).render(
  <main className="container py-4">
    <h1>Shared controls preview</h1>
    {options.get('screen') === 'field' ? <FieldPreview /> : <ConfirmationPreview />}
  </main>,
);
