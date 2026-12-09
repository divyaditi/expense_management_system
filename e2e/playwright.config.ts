import { defineConfig, devices } from '@playwright/test';
import { foundationSeed } from './support/foundation';
import { identityOrigin } from './support/identity-origin';
import { recordsOrigin } from './support/records-origin';
import { budgetsOrigin } from './support/budgets-origin';

const preview = foundationSeed('FAC-001', 'local-preview').test_harness;
const production = foundationSeed('FAC-001', 'api-served-build').test_harness;

export default defineConfig({
  testDir: './tests',
  workers: 1,
  fullyParallel: false,
  retries: 0,
  use: {
    baseURL: preview.workspace_origin,
    headless: true,
    trace: 'on',
    screenshot: 'on',
    video: 'on',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      command: `bash ../e2e/support/start-foundation.sh budgets ${new URL(budgetsOrigin).port}`,
      cwd: '../backend',
      url: `${budgetsOrigin}/api/health`,
      env: { E2E_BUDGETS_MYSQL_URL: process.env.EXPENSE_TEST_MYSQL_URL ?? '' },
      ignoreHTTPSErrors: true,
      stdout: 'pipe',
      reuseExistingServer: false,
      timeout: 180000,
    },
    {
      command: `bash ../e2e/support/start-foundation.sh records ${new URL(recordsOrigin).port}`,
      cwd: '../backend',
      url: `${recordsOrigin}/api/health`,
      ignoreHTTPSErrors: true,
      stdout: 'pipe',
      reuseExistingServer: false,
      timeout: 180000,
    },
    {
      command: `bash ../e2e/support/start-foundation.sh identity ${new URL(identityOrigin).port}`,
      cwd: '../backend',
      url: `${identityOrigin}/api/health`,
      ignoreHTTPSErrors: true,
      stdout: 'pipe',
      reuseExistingServer: false,
      timeout: 180000,
    },
    {
      command: `bash ../e2e/support/start-foundation.sh api ${new URL(production.api_origin).port}`,
      cwd: '../backend',
      url: new URL(production.workspace_path, production.api_origin).href,
      stdout: 'pipe',
      reuseExistingServer: false,
      timeout: 180000,
    },
    {
      command: `API_PROXY_TARGET=${preview.api_origin} bash ../e2e/support/start-foundation.sh preview ${new URL(preview.workspace_origin).port}`,
      cwd: '../frontend',
      url: new URL(preview.workspace_path, preview.workspace_origin).href,
      stdout: 'pipe',
      reuseExistingServer: false,
      timeout: 180000,
    },
  ],
});
