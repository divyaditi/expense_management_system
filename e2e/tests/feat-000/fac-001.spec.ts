import { expect, test } from '@playwright/test';
import type { APIResponse, Response } from '@playwright/test';
import { connectionButton, foundationSeed, overviewHeading, overviewLink, workspaceNav } from '../../support/foundation';

const tags = { tag: ['@FEAT-000', '@FAC-001'] };
const local = foundationSeed('FAC-001', 'local-preview').test_harness;
const health = foundationSeed('FAC-001', 'health-response');
const production = foundationSeed('FAC-001', 'api-served-build').test_harness;

test('Open the workspace in a local preview', tags, async ({ page, request }) => {
  await test.step('Given the local workspace preview and API are running without business data', async () => {
    const [preview, api] = await Promise.all([
      request.get(new URL(local.workspace_path, local.workspace_origin).href),
      request.get(new URL(health.test_harness.path, local.api_origin).href),
    ]);
    await expect(preview).toBeOK();
    await expect(api).toBeOK();
  });
  await test.step('When a visitor opens the workspace home page', async () => {
    await page.goto(local.workspace_path);
  });
  await test.step('Then they see Overview, workspace navigation, and a notice that this is a preview', async () => {
    await expect(overviewHeading(page)).toBeVisible();
    await expect(workspaceNav(page)).toBeVisible();
    await expect(overviewLink(page)).toBeVisible();
    await expect(page.getByText('Workspace preview', { exact: true })).toBeVisible();
  });
  await test.step('And they see that business records are not loaded and business currency is not configured', async () => {
    const details = page.getByRole('table', { name: 'Workspace configuration' });
    await expect(details.getByRole('row').filter({ hasText: 'Business records' }).getByRole('cell', { name: 'Not loaded' })).toBeVisible();
    await expect(details.getByRole('row').filter({ hasText: 'Business currency' }).getByRole('cell', { name: 'Not configured' })).toBeVisible();
  });
});

test('Check API liveness without exposing internal details', tags, async ({ request }) => {
  let response: APIResponse;
  const endpoint = new URL(health.test_harness.path, local.api_origin).href;

  await test.step('Given the local API is running without a database connection', async () => {
    const workspace = await request.get(new URL(local.workspace_path, local.api_origin).href);
    await expect(workspace).toBeOK();
  });
  await test.step('When a visitor requests API health without signing in', async () => {
    response = await request.fetch(endpoint, { method: health.test_harness.method, maxRedirects: 0 });
  });
  await test.step('Then the API returns HTTP 200 with only the liveness status "ok"', async () => {
    expect(response.status()).toBe(health.test_harness.expected_http_status);
    expect(await response.json()).toStrictEqual(health.response_body);
  });
  await test.step('And the response reveals no credentials, configuration, or database state', async () => {
    expect(Object.keys(await response.json())).toEqual(['status']);
  });
});

test('Open the production workspace and API on one origin', tags, async ({ page, request }) => {
  const home = new URL(production.workspace_path, production.api_origin).href;
  const responses = new Map<string, Response>();
  const requestedOrigins = new Set<string>();
  let healthResponse: Response;

  await test.step('Given the API is serving the built workspace without a separate frontend preview server', async () => {
    await expect(await request.get(home, { maxRedirects: 0 })).toBeOK();
    page.on('request', outgoing => requestedOrigins.add(new URL(outgoing.url()).origin));
    page.on('response', incoming => responses.set(incoming.url(), incoming));
  });
  await test.step('When a visitor opens the workspace home page on the API origin', async () => {
    await page.goto(home);
  });
  await test.step('Then the workspace shell and its built assets load from that origin', async () => {
    await expect(page).toHaveURL(home);
    await expect(overviewHeading(page)).toBeVisible();
    await expect(workspaceNav(page)).toBeVisible();
    const assets = await page.evaluate(() => ({
      scripts: Array.from(document.querySelectorAll<HTMLScriptElement>('script[src]'), script => script.src),
      styles: Array.from(document.querySelectorAll<HTMLLinkElement>('link[rel="stylesheet"]'), link => link.href),
    }));
    expect(assets.scripts.length).toBeGreaterThan(0);
    expect(assets.styles.length).toBeGreaterThan(0);
    for (const asset of [...assets.scripts, ...assets.styles]) {
      expect(new URL(asset).origin).toBe(production.api_origin);
      expect(responses.get(asset)?.ok(), `Built asset ${asset} loads successfully`).toBe(true);
    }
    expect([...requestedOrigins]).toEqual([production.api_origin]);
  });
  await test.step("And a direct visit to an unknown workspace page shows the workspace's page-not-found view", async () => {
    const unknown = new URL(production.unknown_workspace_path, production.api_origin).href;
    await page.goto(unknown);
    await expect(page).toHaveURL(unknown);
    await expect(page.getByRole('heading', { name: 'Page not found', level: 1 })).toBeVisible();
  });
  await test.step('And a missing asset or unknown API route returns HTTP 404 instead of the workspace page', async () => {
    for (const path of [production.missing_asset_path, production.unknown_api_path]) {
      const response = await request.get(new URL(path, production.api_origin).href, {
        headers: { accept: 'text/html' }, maxRedirects: 0,
      });
      expect(response.status(), path).toBe(404);
      expect(response.headers()['content-type'], path).not.toMatch(/^text\/html\b/i);
    }
  });
  await test.step('When the visitor checks the API connection from Overview', async () => {
    await overviewLink(page).click();
    [healthResponse] = await Promise.all([
      page.waitForResponse(response => new URL(response.url()).pathname === health.test_harness.path),
      connectionButton(page).click(),
    ]);
  });
  await test.step('Then the request stays on the same origin and Overview reports that the API is reachable', async () => {
    expect(healthResponse.url()).toBe(new URL(health.test_harness.path, production.api_origin).href);
    expect(healthResponse.ok()).toBe(true);
    expect(healthResponse.request().redirectedFrom()).toBeNull();
    expect([...requestedOrigins]).toEqual([production.api_origin]);
    await expect(page.getByRole('status')).toHaveText('API reachable');
  });
});
