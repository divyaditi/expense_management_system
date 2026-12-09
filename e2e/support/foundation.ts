import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type { Locator, Page } from '@playwright/test';
import { expect } from '@playwright/test';

const seed = JSON.parse(readFileSync(resolve(__dirname, '../fixtures/feat-000-foundation.seed.json'), 'utf8'));

export function foundationSeed(facId: string, recordId: string) {
  if (!seed.scenarios[facId]?.includes(recordId)) {
    throw new Error(`${recordId} is not a seed record for ${facId}`);
  }
  return seed.fixture_records[recordId];
}

export const overviewHeading = (page: Page) => page.getByRole('heading', { name: 'Overview', level: 1 });
export const workspaceNav = (page: Page) => page.getByRole('navigation', { name: 'Workspace', exact: true });
export const overviewLink = (page: Page) => workspaceNav(page).getByRole('link', { name: 'Overview' });
export const connectionButton = (page: Page) => page.getByRole('button', { name: 'Check API connection' });

export async function expectVisibleKeyboardFocus(control: Locator) {
  await expect(control).toBeFocused();
  await expect(control).toBeInViewport();
  await expect.poll(() => control.evaluate(element => {
    const { outlineStyle, outlineWidth, outlineColor, boxShadow } = getComputedStyle(element);
    const visibleOutline = !['none', 'hidden'].includes(outlineStyle) &&
      parseFloat(outlineWidth) > 0 && !['transparent', 'rgba(0, 0, 0, 0)'].includes(outlineColor);
    return element.matches(':focus-visible') && (visibleOutline || boxShadow !== 'none');
  })).toBe(true);
}
