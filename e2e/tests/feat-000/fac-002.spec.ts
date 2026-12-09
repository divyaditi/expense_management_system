import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import {
  connectionButton, expectVisibleKeyboardFocus, foundationSeed, overviewHeading, overviewLink, workspaceNav,
} from '../../support/foundation';

const tags = { tag: ['@FEAT-000', '@FAC-002'] };
const preview = foundationSeed('FAC-002', 'local-preview').test_harness;
const wide = foundationSeed('FAC-002', 'wide-viewport').test_harness;
const narrow = foundationSeed('FAC-002', 'narrow-viewport').test_harness;
const controls = foundationSeed('FAC-002', 'shared-controls-preview').test_harness;
const controlledHealth = foundationSeed('FAC-002', 'controlled-health-check').test_harness;
const health = foundationSeed('FAC-002', controlledHealth.retry_response_ref);
const skipLink = (page: Page) => page.getByRole('link', { name: 'Skip to main content' });
const theme = (page: Page) => page.getByRole('button', { name: 'Dark mode' });

async function openOverview(page: Page, viewport: { width: number; height: number }) {
  await page.setViewportSize(viewport);
  await page.goto(preview.workspace_path);
  await expect(overviewHeading(page)).toBeVisible();
}

async function layout(page: Page) {
  const [navigation, main] = await Promise.all([
    workspaceNav(page).boundingBox(), page.getByRole('main').boundingBox(),
  ]);
  if (!navigation || !main) throw new Error('Workspace navigation and main content must be rendered');
  return {
    sideRail: navigation.x + navigation.width <= main.x,
    aboveContent: navigation.y + navigation.height <= main.y,
    overlappingColumns: navigation.x < main.x + main.width && main.x < navigation.x + navigation.width,
  };
}

async function activateOverview(page: Page) {
  await Promise.all([
    page.waitForEvent('framenavigated', frame => frame === page.mainFrame() &&
      frame.url() === new URL(preview.workspace_path, preview.workspace_origin).href),
    page.keyboard.press('Enter'),
  ]);
  await expect(overviewHeading(page)).toBeVisible();
}

function controlsPath(screen: string) {
  const params = new URLSearchParams({ ...controls, screen });
  return `/shared-controls/?${params}`;
}

test('Navigate the desktop workspace without a mouse', tags, async ({ page }) => {
  await test.step('Given a keyboard user opens Overview in a wide browser window', async () => {
    await openOverview(page, wide.viewport);
  });
  await test.step('When they tab into the workspace', async () => {
    await page.keyboard.press('Tab');
  });
  await test.step('Then the skip link shows visible focus and moves focus to the main content when activated', async () => {
    await expectVisibleKeyboardFocus(skipLink(page));
    await page.keyboard.press('Enter');
    await expect(page.getByRole('main')).toBeFocused();
  });
  await test.step('When they use the keyboard to reach the workspace navigation and theme control', async () => {
    await page.keyboard.press('Shift+Tab');
    await expect(theme(page)).toBeFocused();
    await page.keyboard.press('Shift+Tab');
  });
  await test.step('Then navigation appears in a side rail and identifies Overview as the current page', async () => {
    await expect(workspaceNav(page)).toBeVisible();
    await expect.poll(async () => (await layout(page)).sideRail).toBe(true);
    await expect(overviewLink(page)).toHaveAttribute('aria-current', 'page');
  });
  await test.step('And the navigation link and theme control show visible focus and can be activated with the keyboard', async () => {
    await expectVisibleKeyboardFocus(overviewLink(page));
    await page.keyboard.press('Tab');
    await expectVisibleKeyboardFocus(theme(page));
    await expect(theme(page)).toHaveAttribute('aria-pressed', 'false');
    await page.keyboard.press('Space');
    await expect(theme(page)).toHaveAttribute('aria-pressed', 'true');
    await page.keyboard.press('Shift+Tab');
    await expect(overviewLink(page)).toBeFocused();
    await activateOverview(page);
  });
});

test('Use compact navigation without losing keyboard access', tags, async ({ page }) => {
  await test.step('Given a keyboard user opens Overview in a narrow browser window', async () => {
    await openOverview(page, narrow.viewport);
  });
  await test.step('When they move through the workspace controls with Tab and Shift+Tab', async () => {
    await page.keyboard.press('Tab');
    await page.keyboard.press('Tab');
    await page.keyboard.press('Shift+Tab');
  });
  await test.step('Then workspace navigation sits above the content instead of in a side rail', async () => {
    await expect(workspaceNav(page)).toBeVisible();
    await expect.poll(() => layout(page)).toEqual({ sideRail: false, aboveContent: true, overlappingColumns: true });
  });
  await test.step('And the skip link, Overview link, and theme control remain reachable with visible focus', async () => {
    await expectVisibleKeyboardFocus(skipLink(page));
    await page.keyboard.press('Tab');
    await expectVisibleKeyboardFocus(overviewLink(page));
    await page.keyboard.press('Tab');
    await expectVisibleKeyboardFocus(theme(page));
    await page.keyboard.press('Shift+Tab');
    await expectVisibleKeyboardFocus(overviewLink(page));
  });
  await test.step('And they can activate the Overview link with the keyboard', async () => {
    await activateOverview(page);
  });
});

test('Identify and correct a field on a consuming screen', tags, async ({ page }) => {
  const field = page.getByRole('textbox', { name: controls.field_label });
  await test.step('Given a controlled preview of a screen using a shared field with a label and a hint', async () => {
    await page.goto(controlsPath('field'));
    await expect(page.getByText(controls.field_hint, { exact: true })).toBeVisible();
  });
  await test.step('When the visitor focuses the field and submits an invalid value', async () => {
    await page.keyboard.press('Tab');
    await expect(field).toBeFocused();
    await field.fill(controls.invalid_value);
    await page.keyboard.press('Enter');
  });
  await test.step('Then the field has the same visible and accessible name', async () => {
    await expect(page.getByText(controls.field_label, { exact: true })).toBeVisible();
    await expect(field).toHaveAccessibleName(controls.field_label);
  });
  await test.step('And assistive technology can identify the field as invalid and read its hint and error', async () => {
    await expect(field).toHaveAttribute('aria-invalid', 'true');
    await expect(page.getByText(controls.field_error, { exact: true })).toBeVisible();
    await expect(field).toHaveAccessibleDescription(`${controls.field_hint} ${controls.field_error}`);
  });
});

test('Cancel a confirmation and return to the task', tags, async ({ page }) => {
  const openingControl = page.getByRole('button', { name: controls.opening_control_label });
  const dialog = page.getByRole('dialog', { name: controls.dialog_title });
  const cancel = dialog.getByRole('button', { name: 'Cancel', exact: true });
  const confirm = dialog.getByRole('button', { name: 'Confirm', exact: true });

  await test.step('Given a controlled preview of a screen with a shared confirmation dialog and a fallback focus target', async () => {
    await page.goto(controlsPath('dialog'));
    await expect(openingControl).toBeVisible();
    await expect(page.getByRole('button', { name: controls.fallback_focus_label })).toBeVisible();
  });
  await test.step('When the visitor opens the dialog with the keyboard', async () => {
    await page.keyboard.press('Tab');
    await expect(openingControl).toBeFocused();
    await page.keyboard.press('Enter');
  });
  await test.step('Then assistive technology can identify its title and description and focus starts on Cancel', async () => {
    await expect(dialog).toBeVisible();
    await expect(dialog).toHaveAccessibleName(controls.dialog_title);
    await expect(dialog).toHaveAccessibleDescription(controls.dialog_description);
    await expect(cancel).toBeFocused();
  });
  await test.step('And Tab and Shift+Tab cycle between the dialog actions without entering the background page', async () => {
    for (const [key, target] of [['Tab', confirm], ['Tab', cancel], ['Shift+Tab', confirm], ['Shift+Tab', cancel]] as const) {
      await page.keyboard.press(key);
      await expect(target).toBeFocused();
    }
  });
  await test.step('When the visitor presses Escape', async () => {
    await page.keyboard.press('Escape');
  });
  await test.step('Then the dialog closes without confirming and focus returns to the opening control', async () => {
    await expect(dialog).toBeHidden();
    await expect(page.getByText('No changes discarded', { exact: true })).toBeVisible();
    await expect(openingControl).toBeFocused();
  });
  await test.step('When they reopen the dialog and close it after the opening control has been removed', async () => {
    await page.keyboard.press('Enter');
    await expect(cancel).toBeFocused();
    await page.evaluate(() => window.dispatchEvent(new Event('shared-controls:remove-opener')));
    await expect(page.getByText(controls.opening_control_label, { exact: true })).toHaveCount(0);
    await page.keyboard.press('Escape');
  });
  await test.step("Then focus moves to the screen's fallback target", async () => {
    await expect(dialog).toBeHidden();
    await expect(page.getByRole('button', { name: controls.fallback_focus_label })).toBeFocused();
  });
});

test('Hear connection progress and the outcome of a retry', tags, async ({ page }) => {
  const check = connectionButton(page);
  const status = page.getByRole('status');
  const url = new URL(health.test_harness.path, preview.workspace_origin).href;
  let attempts = 0;
  let prematureAttempts = 0;
  let retryStarted = false;
  let sendFailure = () => {};
  const held = new Promise<void>(resolve => { sendFailure = resolve; });

  try {
    await test.step('Given the local preview can hold a health response until the visitor observes the pending state', async () => {
      await page.route(url, async route => {
        attempts += 1;
        if (!retryStarted) {
          if (attempts > 1) prematureAttempts += 1;
          await held;
          await route.fulfill({ status: controlledHealth.first_attempt_http_status, json: { status: 'unavailable' } });
        } else {
          await route.continue();
        }
      });
      await page.goto(preview.workspace_path);
      await expect(overviewHeading(page)).toBeVisible();
    });
    await test.step('When the visitor starts the connection check using the keyboard', async () => {
      for (const control of [skipLink(page), overviewLink(page), theme(page), check]) {
        await page.keyboard.press('Tab');
        await expect(control).toBeFocused();
      }
      await Promise.all([page.waitForRequest(url), page.keyboard.press('Enter')]);
    });
    await test.step('Then the preview shows and announces that the connection is being checked while the response is pending', async () => {
      await expect(status).toBeVisible();
      await expect(status).toHaveText(controlledHealth.expected_pending_label);
      await expect.poll(() => attempts).toBe(1);
    });
    await test.step('And the visitor cannot start a duplicate check while waiting', async () => {
      await expect(check).toBeDisabled();
      await expect(check).toBeFocused();
      await page.keyboard.press('Enter');
      await page.keyboard.press('Space');
      await expect(status).toHaveText(controlledHealth.expected_pending_label);
      expect(attempts).toBe(1);
    });
    await test.step('When the preview receives a failure response', async () => {
      const failure = page.waitForResponse(response => response.url() === url &&
        response.status() === controlledHealth.first_attempt_http_status);
      sendFailure();
      await failure;
    });
    await test.step('Then the visitor sees and hears that the API could not be reached and is offered a retry', async () => {
      await expect(status).toBeVisible();
      await expect(status).toHaveText(controlledHealth.expected_failure_label);
      const alert = page.getByRole('alert');
      await expect(alert).toBeVisible();
      await expect(alert).toContainText('Could not reach the API');
      await expect(alert).toContainText('check the connection again');
      await expect(check).toBeEnabled();
      expect(prematureAttempts).toBe(0);
    });
    await test.step('When they retry and the API responds successfully', async () => {
      await expect(check).toBeFocused();
      retryStarted = true;
      const [retry] = await Promise.all([page.waitForResponse(url), page.keyboard.press('Enter')]);
      expect(retry.status()).toBe(health.test_harness.expected_http_status);
      expect(await retry.json()).toEqual(health.response_body);
    });
    await test.step('Then the preview shows and announces that the API is reachable without moving keyboard focus', async () => {
      await expect(status).toBeVisible();
      await expect(status).toHaveText(controlledHealth.expected_success_label);
      await expect(check).toBeFocused();
      expect(attempts).toBe(2);
    });
  } finally {
    sendFailure();
  }
});
