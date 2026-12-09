import { ApiError, createApiClient } from './client.js';

const fetchDescriptor = Object.getOwnPropertyDescriptor(globalThis, 'fetch');
const fetchMock = jest.fn();

beforeEach(() => {
  fetchMock.mockReset();
  globalThis.fetch = fetchMock;
});

afterEach(() => {
  if (fetchDescriptor) {
    Object.defineProperty(globalThis, 'fetch', fetchDescriptor);
  } else {
    delete globalThis.fetch;
  }
});

test('the client restricts requests to relative API paths', async () => {
  const request = createApiClient();

  await expect(request('https://example.com/api/health')).rejects.toThrow(TypeError);
  await expect(request('/overview')).rejects.toThrow(TypeError);
  expect(fetchMock).not.toHaveBeenCalled();
});

test('safe requests keep credentials same-origin, skip CSRF, and return decoded JSON', async () => {
  const getCsrfToken = jest.fn();
  const request = createApiClient({ getCsrfToken });
  fetchMock.mockResolvedValue({
    ok: true,
    status: 200,
    headers: new Headers({ 'Content-Type': 'application/json; charset=utf-8' }),
    json: jest.fn().mockResolvedValue({ status: 'ok' }),
  });

  await expect(request('/api/health?probe=1', { credentials: 'omit' }))
    .resolves.toEqual({ status: 'ok' });
  expect(getCsrfToken).not.toHaveBeenCalled();
  const [[url, init]] = fetchMock.mock.calls;
  expect(url).toBe('/api/health?probe=1');
  expect(init).toMatchObject({ method: 'GET', credentials: 'same-origin', redirect: 'error' });
  expect(init.headers.get('Accept')).toBe('application/json');
});

test('a JSON write attaches the configured CSRF token and handles an empty response', async () => {
  const getCsrfToken = jest.fn().mockResolvedValue('csrf-token');
  const request = createApiClient({ getCsrfToken, csrfHeader: 'X-Preview-CSRF' });
  fetchMock.mockResolvedValue({ ok: true, status: 204 });

  await expect(request('/api/v1/drafts', { method: 'post', json: { reference: 'sample' } }))
    .resolves.toBeNull();
  expect(getCsrfToken).toHaveBeenCalledTimes(1);
  const [[, init]] = fetchMock.mock.calls;
  expect(init).toMatchObject({ method: 'POST', body: '{"reference":"sample"}' });
  expect(init.headers.get('Content-Type')).toBe('application/json');
  expect(init.headers.get('X-Preview-CSRF')).toBe('csrf-token');
});

test('unauthorized requests surface structured errors and can opt out of expiry notifications',
  async () => {
    const onSessionExpired = jest.fn();
    const request = createApiClient({ onSessionExpired });
    fetchMock.mockResolvedValue({
      ok: false,
      status: 401,
      json: jest.fn()
        .mockResolvedValueOnce({
          message: 'Session expired',
          code: 'session_expired',
          field_errors: {},
          request_id: 'sample-request',
        })
        .mockRejectedValueOnce(new SyntaxError('No JSON body')),
    });

    await expect(request('/api/v1/session')).rejects.toMatchObject({
      name: 'ApiError',
      message: 'Session expired',
      status: 401,
      code: 'session_expired',
      fieldErrors: {},
      requestId: 'sample-request',
    });
    expect(onSessionExpired).toHaveBeenCalledWith(expect.any(ApiError));

    await expect(request('/api/v1/session', { notifySessionExpiry: false })).rejects.toMatchObject({
      message: 'The request could not be completed.',
      status: 401,
      code: 'request_error',
      requestId: null,
    });
    expect(onSessionExpired).toHaveBeenCalledTimes(1);
  });
