import { Status } from './Primitives.jsx';

function decimalParts(value) {
  const [whole, fraction = ''] = value.split('.');
  return { units: BigInt(`${whole}${fraction}`), scale: BigInt(fraction.length) };
}

function usagePercent(used, limit) {
  const spend = decimalParts(used);
  const ceiling = decimalParts(limit);
  return (spend.units * 100n * 10n ** ceiling.scale) / (ceiling.units * 10n ** spend.scale);
}

export default function BudgetUsage({ budget, onEdit }) {
  const { scope_label: scopeLabel, currency, used, limit } = budget;
  const percent = usagePercent(used, limit);
  let tone = 'success';
  let status = 'Within limit';
  if (percent >= 100n) {
    tone = 'error';
    status = 'Limit reached';
  } else if (percent >= 80n) {
    tone = 'neutral';
    status = 'Near limit';
  }

  return (
    <li className="d-flex flex-wrap align-items-center justify-content-between gap-3 p-3 border-top">
      <div className="text-break">
        <h3 className="h6">{scopeLabel}</h3>
        <p className="mb-2">{currency} {used} used of {currency} {limit}</p>
        <meter className="w-100 d-block mb-2" min={0} max={100}
          value={Number(percent > 100n ? 100n : percent)}
          aria-label={`${scopeLabel} limit usage`} aria-valuetext={`${percent}%`} />
        <div className="d-flex flex-wrap align-items-center gap-2">
          <span>{String(percent)}%</span>
          <Status tone={tone}>{status}</Status>
        </div>
      </div>
      {onEdit && (
        <button type="button" className="btn btn-shell" aria-label={`Edit limit for ${scopeLabel}`}
          onClick={() => onEdit(budget)}>Edit limit</button>
      )}
    </li>
  );
}
