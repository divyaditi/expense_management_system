import { FormField } from './Primitives.jsx';
import { isReportingMonth } from '../routes.js';

export default function MonthSelector({ month, onMonthChange }) {
  return (
    <FormField label="Reporting month" type="month" min="1000-01" max="9999-12"
      required value={month} onChange={(event) => {
        const { value, validity } = event.currentTarget;
        if (validity.valid && isReportingMonth(value)) {
          onMonthChange(value);
        }
      }} />
  );
}
