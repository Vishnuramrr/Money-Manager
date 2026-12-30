import { expect, test } from '@playwright/test';
for (const width of [1280, 390, 320]) {
 test(`AI Chat shortcut is visible on every page and navigates directly at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 });
  let chatRequests = 0;
  page.on('request', request => { if (request.url().includes('/api/ai/chat')) chatRequests++; });
  for (const route of ['dashboard', 'accounts', 'transactions', 'budgets', 'settings', 'calculator', 'chat']) {
   await page.goto('/#' + route);
   const shortcut = page.getByRole('link', { name: 'Open AI Chat', exact: true });
   await expect(shortcut).toBeVisible();
   await expect(page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'AI Chat', exact: true })).toHaveCount(0);
   await expect(shortcut).toHaveAttribute('href', '#chat');
   await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
   await expect(shortcut).toBeInViewport();
   const bounds = await shortcut.boundingBox();
   expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
   expect(bounds.height).toBeGreaterThanOrEqual(44);
   await shortcut.click();
   await expect(page).toHaveURL(/#chat$/);
   await expect(page.getByRole('heading', { name: 'AI chat', exact: true })).toBeVisible();
   expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  expect(chatRequests).toBe(0);
 });
}
test('AI Chat shortcut supports keyboard navigation and dark theme', async ({ page }) => {
 await page.addInitScript(() => localStorage.setItem('smart-finance-theme', 'dark'));
 await page.goto('/#transactions');
 const shortcut = page.getByRole('link', { name: 'Open AI Chat', exact: true });
 await expect(shortcut).toHaveCSS('color', 'rgb(255, 255, 255)');
 await shortcut.focus();
 await shortcut.press('Enter');
 await expect(page.getByRole('heading', { name: 'AI chat', exact: true })).toBeVisible();
 await expect(shortcut).toHaveAttribute('aria-current', 'page');
});
