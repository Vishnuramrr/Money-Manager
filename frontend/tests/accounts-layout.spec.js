import { expect, test } from '@playwright/test';
const accounts = [
 { id: 901, name: 'Demo Bank', kind: 'bank', opening_date: '2026-01-01', opening_balance_minor: '0' },
 { id: 902, name: 'Cash reserve', kind: 'cash', opening_date: '2026-01-01', opening_balance_minor: '0' },
];
async function fixture(page, limit = '2000000') {
 await page.route('**/api/accounts', route => route.fulfill({ json: accounts }));
 await page.route('**/api/dashboard/balances?*', route => route.fulfill({ json: { balance_as_of: '2026-12-29', total_balance_minor: '3157900', account_balances: [{ id: 901, balance_minor: '3163100' }, { id: 902, balance_minor: '-5200' }] } }));
 await page.route('**/api/dashboard/budget-status?*', route => route.fulfill({ json: { overall_budget: { limit_minor: limit, spent_minor: '2692100', remaining_minor: limit === null ? null : '0', overage_minor: limit === null ? null : '692100' }, category_budgets: [] } }));
}
test('reference Accounts layout uses exact balances and budget values in both themes and on mobile', async ({ page }, info) => {
 await fixture(page);
 await page.goto('/#accounts');
 const list = page.getByRole('region', { name: 'Account list', exact: true });
 const budgets = page.getByRole('region', { name: 'Budgets', exact: true });
 await expect(list.locator('.account-ledger-total')).toContainText('₹31,579.00');
 await expect(list.locator('.account-ledger-row')).toHaveCount(2);
 await expect(list.locator('.destructive')).toContainText('₹52.00');
 await expect(budgets.locator('.budget-usage-ring')).toHaveAttribute('aria-label', '135% of limit used');
 await expect(budgets.locator('.budget-overview-values dd')).toHaveText(['₹20,000.00', '₹26,921.00', '₹6,921.00']);
 for (const width of [1440, 390, 320]) {
  await page.setViewportSize({ width, height: 1000 });
  const [left, right] = await Promise.all([list.boundingBox(), budgets.boundingBox()]);
  if (width === 1440) expect(left.x + left.width).toBeLessThan(right.x);
  else expect(right.y).toBeGreaterThan(left.y + left.height);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  for (const theme of ['light', 'dark']) {
   await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
   await page.screenshot({ path: info.outputPath(`accounts-${width}-${theme}.png`), fullPage: true });
  }
 }
 await page.getByRole('button', { name: 'New account', exact: true }).click();
 await expect(page.getByRole('dialog')).toBeVisible();
 await page.getByRole('button', { name: 'Cancel', exact: true }).click();
 await list.getByRole('button', { name: 'Edit account', exact: true }).first().click();
 await expect(page.getByLabel('Account name', { exact: true })).toHaveValue('Demo Bank');
});
test('budget ring handles missing and zero limits without infinity', async ({ page }) => {
 for (const limit of [null, '0']) {
  await fixture(page, limit);
  await page.goto('/#accounts');
  await expect(page.locator('.budget-usage-ring')).toBeVisible();
  await expect(page.locator('.budget-usage-ring')).toContainText('—');
  expect(await page.locator('.budget-ring-progress').getAttribute('stroke-dasharray')).not.toMatch(/Infinity|NaN/);
  await expect(page.getByRole('button', { name: 'New budget' })).toBeVisible();
 }
});

test('budget create and edit dialogs use the reference style on desktop and mobile', async ({ page }, info) => {
 await fixture(page);
 await page.route('**/api/budgets?*', route => route.fulfill({ json: [{ id: 41, category_id: null, limit_minor: '2000000' }] }));
 await page.goto('/#accounts');
 for (const width of [1280, 390, 320]) {
  await page.setViewportSize({ width, height: 900 });
  for (const action of ['New budget', 'Edit limit']) {
   await page.getByRole('button', { name: action, exact: true }).click();
   const dialog = page.getByRole('dialog');
   await expect(dialog.locator('.budget-form')).toBeVisible();
   await expect(dialog.locator('.dialog-head')).toHaveCSS('background-color', 'rgb(96, 35, 184)');
   await expect(dialog.getByLabel('Budget month')).toHaveAttribute('readonly', '');
   await expect(dialog.getByLabel('Monthly limit (₹)')).toBeVisible();
   const [cancel, save] = await Promise.all([dialog.getByRole('button', { name: 'Cancel', exact: true }).boundingBox(), dialog.getByRole('button', { name: 'Save budget', exact: true }).boundingBox()]);
   expect(save.width).toBeGreaterThan(cancel.width);
   expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
   for (const theme of ['light', 'dark']) {
    await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
    await dialog.screenshot({ path: info.outputPath(`budget-${action}-${width}-${theme}.png`) });
   }
   await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
  }
 }
});

test('New and Edit account dialogs share the budget design without changing field values', async ({ page }, info) => {
 await fixture(page);
 await page.goto('/#accounts');
 for (const width of [1280, 390, 320]) {
  await page.setViewportSize({ width, height: 900 });
  for (const action of ['New account', 'Edit account']) {
   await page.getByRole('button', { name: action, exact: true }).first().click();
   const dialog = page.getByRole('dialog');
   await expect(dialog.locator('.account-form')).toBeVisible();
   await expect(dialog.locator('.dialog-head')).toHaveCSS('background-color', 'rgb(96, 35, 184)');
   await expect(dialog.getByLabel('Account name', { exact: true })).toHaveValue(action === 'Edit account' ? 'Demo Bank' : '');
   await expect(dialog.locator('select[name=kind]')).toHaveValue(action === 'Edit account' ? 'bank' : 'cash');
   await expect(dialog.getByLabel('Opening balance (₹)')).toHaveValue('0.00');
   await expect(dialog.getByText('Opening details can be changed before the account has transaction history.')).toHaveCount(0);
   const [cancel, save] = await Promise.all([dialog.getByRole('button', { name: 'Cancel', exact: true }).boundingBox(), dialog.getByRole('button', { name: 'Save account', exact: true }).boundingBox()]);
   expect(save.width).toBeGreaterThan(cancel.width);
   expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
   for (const theme of ['light', 'dark']) {
    await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
    await dialog.screenshot({ path: info.outputPath(`account-${action}-${width}-${theme}.png`) });
   }
   await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
  }
 }
});
