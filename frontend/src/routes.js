export function readBrowserRoute() {
  const { pathname: path, search, hash } = window.location;
  let credential = null;

  if ((path === '/accept-invitation' || path === '/reset') && hash) {
    credential = new URLSearchParams(hash.slice(1)).get('credential');
    window.history.replaceState(window.history.state, '', `${path}${search}`);
  }

  return { path, credential };
}
