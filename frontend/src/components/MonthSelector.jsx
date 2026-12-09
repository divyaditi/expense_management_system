import { FormField } from './Primitives.jsx';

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
