import { useRef, useState } from 'react';
import {
  Card, EmptyState, FormField, LiveStatus, PageHeading, ScrollableTable,
} from '../../components/Primitives.jsx';
import {
  CATEGORIES_URL, FormProblem, RecordDialog, ResourceState, useRecordQuery,
} from './RecordControls.jsx';

function CategoryDialog({ category, request, fallbackRef, onClose, onCommit }) {
  const [name, setName] = useState(category?.name ?? '');
  const [failure, setFailure] = useState(null);
  const [pending, setPending] = useState(false);
  const formRef = useRef(null);

  async function save(event) {
    event.preventDefault();
    if (pending) {
      return;
    }
    const trimmed = name.trim();
    if (!trimmed || trimmed.length > 120) {
      setFailure({ message: 'Check the category name.', fields: { name: 'Enter 1 to 120 characters.' } });
      return;
    }
    setFailure(null);
    setPending(true);
    try {
      const url = category ? `${CATEGORIES_URL}/${encodeURIComponent(category.id)}` : CATEGORIES_URL;
      const saved = await request(url, { method: category ? 'PATCH' : 'POST', json: { name: trimmed } });
      onCommit(saved.name, Boolean(category));
    } catch (error) {
      if (error.status === 422 || error.status === 409) {
        setFailure({ message: 'Check the category name.', fields: { name: error.fieldErrors?.name ?? error.message } });
      } else {
        setFailure({ message: 'Could not confirm the change. Check the category list before trying again.' });
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <RecordDialog title={category ? 'Rename category' : 'Add category'} initialField="name"
      fallbackRef={fallbackRef} pending={pending} onClose={onClose}>
      <form ref={formRef} noValidate onSubmit={save} aria-busy={pending}>
        <FormProblem failure={failure} formRef={formRef} />
        <FormField label="Category name" name="name" required maxLength={120} value={name}
          onChange={(event) => setName(event.currentTarget.value)}
          error={failure?.fields?.name} readOnly={pending} />
        <div className="dialog-actions">
          <button type="button" className="btn btn-shell" onClick={onClose} disabled={pending}>Cancel</button>
          <button type="submit" className="btn btn-teal" aria-disabled={pending}>
            {pending ? 'Saving…' : 'Save category'}
          </button>
        </div>
      </form>
    </RecordDialog>
  );
}

export default function Categories({ request, revision, onRecordsChanged }) {
  const [retry, setRetry] = useState(0);
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState('');
  const addRef = useRef(null);
  const categories = useRecordQuery(request, CATEGORIES_URL, `${revision}:${retry}`);

  function open(category) {
    setNotice('');
    setDialog({ category });
  }

  function committed(name, renamed) {
    setDialog(null);
    setNotice(renamed ? `Category renamed to ${name}.` : `Category ${name} added.`);
    onRecordsChanged();
  }

  return (
    <>
      <PageHeading eyebrow="Financial records" title="Categories"
        description="Manage the shared categories used to organize expenses."
        actions={(
          <button type="button" className="btn btn-teal" ref={addRef} onClick={() => open(null)}>
            Add category
          </button>
        )} />
      <LiveStatus>{notice && <p className="status-success">{notice}</p>}</LiveStatus>
      <Card title="Expense categories">
        <ResourceState {...categories} label="categories" onRetry={() => setRetry((value) => value + 1)}>
          {categories.data?.length === 0 ? (
            <EmptyState title="No categories yet">Add a category to start organizing expenses.</EmptyState>
          ) : (
            <ScrollableTable label="Expense categories">
              <thead><tr><th scope="col">Name</th><th scope="col">Actions</th></tr></thead>
              <tbody>{categories.data?.map((category) => (
                <tr key={category.id}>
                  <th scope="row">{category.name}</th>
                  <td>
                    <button type="button" className="btn btn-shell" onClick={() => open(category)}>
                      Rename<span className="visually-hidden"> {category.name}</span>
                    </button>
                  </td>
                </tr>
              ))}</tbody>
            </ScrollableTable>
          )}
        </ResourceState>
      </Card>
      {dialog && <CategoryDialog {...dialog} request={request} fallbackRef={addRef}
        onClose={() => setDialog(null)} onCommit={committed} />}
    </>
  );
}
