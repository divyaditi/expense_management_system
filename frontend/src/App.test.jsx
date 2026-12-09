import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import App from './App.jsx';

const client = jest.requireActual('./api/client.js');
const primitives = jest.requireActual('./components/Primitives.jsx');

afterEach(() => jest.restoreAllMocks());

/** Run 4d2511bff8734343aefca8b7f910b4a3, TASK-002, AC-002: skip target and theme control. */
test('the overview exposes a focusable skip target and a native theme toggle', () => {
  render(<App pathname="/" />);

  const main = screen.getByRole('main');
  const skipLink = screen.getByRole('link', { name: 'Skip to main content' });
  expect(skipLink.getAttribute('href')).toBe(`#${main.id}`);
  main.focus();
  expect(document.activeElement).toBe(main);

  const navigation = screen.getByRole('navigation', { name: 'Workspace' });
  const links = within(navigation).getAllByRole('link');
  expect(links.map((link) => link.getAttribute('href'))).toEqual(['/']);
  expect(links[0].getAttribute('aria-current')).toBe('page');

  const toggle = screen.getByRole('button', { name: 'Dark mode', pressed: false });
  fireEvent.click(toggle);
  expect(toggle.getAttribute('aria-pressed')).toBe('true');
  expect(document.documentElement.getAttribute('data-bs-theme')).toBe('dark');
});

test('an unregistered path keeps the workspace navigation without showing overview content', () => {
  render(<App pathname="/unregistered" />);

  expect(screen.getByRole('heading', { name: 'Page not found' })).toBeTruthy();
  const navigation = screen.getByRole('navigation', { name: 'Workspace' });
  expect(within(navigation).getByRole('link', { name: 'Overview' }).hasAttribute('aria-current'))
    .toBe(false);
  expect(screen.queryByRole('button', { name: 'Check API connection' })).toBeNull();
});

test('a route render failure leaves the workspace available and can be retried', () => {
  const failure = new Error('Route render failed');
  const heading = jest.spyOn(primitives, 'PageHeading').mockImplementation(() => {
    throw failure;
  });
  const onCaughtError = jest.fn();
  render(<App pathname="/" />, { onCaughtError });

  expect(onCaughtError).toHaveBeenCalledWith(failure, expect.anything());
  expect(screen.getByRole('alert').textContent).toContain('Could not display this page');
  expect(screen.getByRole('navigation', { name: 'Workspace' })).toBeTruthy();
  const toggle = screen.getByRole('button', { name: 'Dark mode' });
  fireEvent.click(toggle);

  heading.mockRestore();
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(screen.getByRole('heading', { name: 'Overview' })).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(toggle.getAttribute('aria-pressed')).toBe('true');
});

test('the connection check prevents duplicate requests and reports a healthy API', async () => {
  const request = jest.spyOn(client, 'apiRequest').mockResolvedValue({ status: 'ok' });
  render(<App pathname="/" />);
  const button = screen.getByRole('button', { name: 'Check API connection' });

  fireEvent.click(button);
  expect(screen.getByRole('status').textContent).toBe('Checking connection');
  expect(button.getAttribute('aria-disabled')).toBe('true');
  fireEvent.click(button);
  expect(request).toHaveBeenCalledTimes(1);
  expect(request).toHaveBeenCalledWith('/api/health', { cache: 'no-store' });

  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('API reachable'));
  expect(button.getAttribute('aria-disabled')).toBe('false');
});

test('the connection check reports request failures and unexpected health responses', async () => {
  jest.spyOn(client, 'apiRequest')
    .mockRejectedValueOnce(new Error('Network unavailable'))
    .mockResolvedValueOnce(null);
  render(<App pathname="/" />);
  const button = screen.getByRole('button', { name: 'Check API connection' });

  fireEvent.click(button);
  expect((await screen.findByRole('alert')).textContent).toContain('Could not reach the API');

  fireEvent.click(button);
  expect(screen.queryByRole('alert')).toBeNull();
  await screen.findByRole('alert');
  expect(screen.getByRole('status').textContent).toBe('API unreachable');
});
