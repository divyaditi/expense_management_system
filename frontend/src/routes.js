export function isReportingMonth(value) {
  return typeof value === 'string' && /^[1-9]\d{3}-(0[1-9]|1[0-2])$/.test(value);
}

export function transactionsRoute(month) {
  return `/transactions?month=${encodeURIComponent(month)}`;
}

export function readBrowserRoute() {
  const { pathname: path, search, hash } = window.location;
  let credential = null;

  if ((path === '/accept-invitation' || path === '/reset') && hash) {
    credential = new URLSearchParams(hash.slice(1)).get('credential');
    window.history.replaceState(window.history.state, '', `${path}${search}`);
  }

  const months = new URLSearchParams(search).getAll('month');
  const month = path === '/transactions' && months.length === 1 && isReportingMonth(months[0])
    ? months[0] : null;
  return { path, credential, month };
}
