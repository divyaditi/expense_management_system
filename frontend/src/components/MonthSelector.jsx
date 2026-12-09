import { FormField } from './Primitives.jsx';

export function currentReportingMonth() {
  const today = new Date();
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`;
}

export default function MonthSelector({ month, onMonthChange }) {
  return (
    <FormField label="Reporting month" type="month" min="1000-01" max="9999-12"
      required value={month} onChange={(event) => {
        const { value, validity } = event.currentTarget;
        if (validity.valid && /^[1-9]\d{3}-(0[1-9]|1[0-2])$/.test(value)) {
          onMonthChange(value);
        }
      }} />
  );
}
