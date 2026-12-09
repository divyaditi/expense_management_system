const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

export class ApiError extends Error {
  constructor(status, details) {
    super(details?.message || 'The request could not be completed.');
    this.name = 'ApiError';
    this.status = status;
    this.code = details?.code ?? 'request_error';
    this.fieldErrors = details?.field_errors ?? {};
    this.requestId = details?.request_id ?? null;
  }
}

export function createApiClient({ getCsrfToken, csrfHeader = 'X-CSRF-Token', onSessionExpired } = {}) {
  return async function request(path, options = {}) {
    const { json, notifySessionExpiry = true, rawResponse = false, ...init } = options;
    const url = new URL(path, window.location.origin);

    if (!path.startsWith('/api/') || url.origin !== window.location.origin
      || !url.pathname.startsWith('/api/') || url.hash) {
      throw new TypeError('API requests must use a relative /api/ URL.');
    }

    const method = (init.method ?? 'GET').toUpperCase();
    const headers = new Headers(init.headers);
    headers.set('Accept', 'application/json');

    if (json !== undefined) {
      headers.set('Content-Type', 'application/json');
    }

    if (!SAFE_METHODS.has(method)) {
      const token = await getCsrfToken?.();
      if (token) {
        headers.set(csrfHeader, token);
      }
    }

    const response = await fetch(`${url.pathname}${url.search}`, {
      ...init,
      method,
      headers,
      body: json === undefined ? init.body : JSON.stringify(json),
      credentials: 'same-origin',
      redirect: 'error',
    });

    if (!response.ok) {
      const details = await response.json().catch(() => null);
      const error = new ApiError(response.status, details);

      if (response.status === 401 && notifySessionExpiry) {
        onSessionExpired?.(error);
      }

      throw error;
    }

    if (rawResponse) {
      return response;
    }

    if (response.status === 204 || response.status === 205 || method === 'HEAD') {
      return null;
    }

    if (response.headers.get('content-type')?.includes('application/json')) {
      return response.json();
    }

    return response;
  };
}

export const apiRequest = createApiClient();

async function readSession(pendingResponse) {
  const context = await pendingResponse;
  const { account, csrf_token: csrfToken } = context ?? {};
  if (!account?.id || typeof account.name !== 'string' || !['owner', 'staff'].includes(account.role)
    || typeof csrfToken !== 'string' || !csrfToken) {
    throw new ApiError(502);
  }
  return context;
}

export function getSession(signal) {
  return readSession(apiRequest('/api/v1/auth/session', { signal, cache: 'no-store' }));
}

export async function getPasswordMinimum(signal) {
  const policy = await apiRequest('/api/v1/auth/password-policy', { signal, cache: 'no-store' });
  const minimum = policy?.minimum_password_length;
  if (!Number.isInteger(minimum) || minimum < 1) {
    throw new ApiError(502);
  }
  return minimum;
}

export function submitAuth(action, json, signal) {
  const response = apiRequest(`/api/v1/auth${action}`, {
    method: 'POST', json, signal, cache: 'no-store', notifySessionExpiry: false,
  });
  return action === '/login' ? readSession(response) : response;
}
