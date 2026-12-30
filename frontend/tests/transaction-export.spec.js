import { expect, test } from '@playwright/test';
import { readFile } from 'node:fs/promises';
const row = (id, day) => ({ id, kind: 'expense', amount_minor: '12345', transaction_date: day, description: 'Rent ' + id, category_name: 'Housing', account_name: 'Bank', destination_account_name: null, note: null });
async function savedView(page) {
 await page.addInitScript(() => localStorage.setItem('smart-finance-transactions-view', JSON.stringify({ filters: { search: 'Rent', kind: 'expense', account_id: '', category_id: '', start: '2026-11-01', end: '2026-11-30' } })));
}
test('export date range keeps search and filters and includes matching later pages', async ({ page }) => {
 await savedView(page);
 const exported = [];
 await page.route('**/api/transactions?*', route => {
  const query = new URL(route.request().url()).searchParams;
  if (query.get('limit') !== '200') return route.fulfill({ json: { items: [], next_cursor: null } });
  exported.push(Object.fromEntries(query));
  return route.fulfill({ json: query.get('cursor') ? { items: [row(2, '2026-12-20')], next_cursor: null } : { items: [row(1, '2026-12-05')], next_cursor: 'later-page' } });
 });
 await page.goto('/#transactions');
 await page.getByRole('button', { name: 'Download transactions CSV' }).click();
 const dialog = page.getByRole('dialog', { name: 'Export transactions' });
 await expect(dialog.getByLabel('From date')).toHaveValue('2026-11-01');
 await dialog.getByLabel('From date').fill('2026-12-05');
 await dialog.getByLabel('To date').fill('2026-12-20');
 const downloadEvent = page.waitForEvent('download');
 await dialog.getByRole('button', { name: 'Export CSV', exact: true }).click();
 const download = await downloadEvent;
 const csv = await readFile(await download.path(), 'utf8');
 expect(csv.trim().split(/\r?\n/)).toHaveLength(3);
 expect(csv).toContain('2026-12-05,"Rent 1",expense,"Housing","Bank","",-123.45');
 expect(csv).toContain('2026-12-20,"Rent 2",expense,"Housing","Bank","",-123.45');
 expect(exported).toHaveLength(2);
 for (const query of exported) expect(query).toMatchObject({ start: '2026-12-05', end: '2026-12-20', search: 'Rent', kind: 'expense', limit: '200' });
 expect(exported[1].cursor).toBe('later-page');
 await expect(dialog).toHaveCount(0);
 await expect(page.getByRole('searchbox', { name: 'Search transactions' })).toHaveValue('Rent');
 await expect(page.getByRole('button', { name: /Remove date filter:/ })).toContainText('Nov');
 await page.getByRole('button', { name: 'Download transactions CSV' }).click();
 await expect(page.getByRole('dialog').getByLabel('From date')).toHaveValue('2026-11-01');
});
test('invalid export range is blocked and cancel does not export', async ({ page }) => {
 const exports = [];
 await page.route('**/api/transactions?*', route => {
  if (new URL(route.request().url()).searchParams.get('limit') === '200') exports.push(route.request().url());
  return route.fulfill({ json: { items: [], next_cursor: null } });
 });
 await page.goto('/#transactions');
 await page.getByRole('button', { name: 'Download transactions CSV' }).click();
 const dialog = page.getByRole('dialog');
 await dialog.getByLabel('From date').fill('2026-12-20');
 await dialog.getByLabel('To date').fill('2026-12-05');
 await dialog.getByRole('button', { name: 'Export CSV', exact: true }).click();
 expect(await dialog.locator('form').evaluate(form => form.checkValidity())).toBe(false);
 await expect(dialog).toBeVisible();
 await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
 expect(exports).toEqual([]);
});
test('blank export dates allow all matches and failures retain dates for retry', async ({ page }) => {
 let fail = true;
 const queries = [];
 await page.route('**/api/transactions?*', route => {
  const query = new URL(route.request().url()).searchParams;
  if (query.get('limit') !== '200') return route.fulfill({ json: { items: [], next_cursor: null } });
  queries.push(Object.fromEntries(query));
  return fail ? route.fulfill({ status: 503, json: { error: { message: 'Please retry.' } } }) : route.fulfill({ json: { items: [], next_cursor: null } });
 });
 await page.goto('/#transactions');
 await page.getByRole('button', { name: 'Download transactions CSV' }).click();
 const dialog = page.getByRole('dialog');
 await dialog.getByLabel('From date').fill('2026-12-01');
 await dialog.getByRole('button', { name: 'Export CSV', exact: true }).click();
 await expect(dialog.getByRole('alert')).toContainText('Please retry.');
 await expect(dialog.getByLabel('From date')).toHaveValue('2026-12-01');
 await dialog.getByLabel('From date').fill('');
 fail = false;
 const downloaded = page.waitForEvent('download');
 await dialog.getByRole('button', { name: 'Export CSV', exact: true }).click();
 expect(await (await downloaded).failure()).toBeNull();
 expect(queries[1].start).toBeUndefined();
 expect(queries[1].end).toBeUndefined();
});

test('export dialog shares the purple rounded design in both themes on desktop and mobile', async ({ page }, info) => {
 await page.goto('/#transactions');
 await page.getByRole('button', { name: 'Download transactions CSV' }).click();
 const dialog = page.getByRole('dialog', { name: 'Export transactions', exact: true });
 await expect(dialog.locator('.dialog-head')).toHaveCSS('background-color', 'rgb(96, 35, 184)');
 for (const width of [1280, 390, 320]) {
  await page.setViewportSize({ width, height: 900 });
  await expect(dialog.getByLabel('From date')).toBeVisible();
  await expect(dialog.getByLabel('To date')).toBeVisible();
  const [cancel, save] = await Promise.all([dialog.getByRole('button', { name: 'Cancel', exact: true }).boundingBox(), dialog.getByRole('button', { name: 'Export CSV', exact: true }).boundingBox()]);
  expect(save.width).toBeGreaterThan(cancel.width);
  expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  for (const theme of ['light', 'dark']) {
   await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
   await dialog.screenshot({ path: info.outputPath(`export-${width}-${theme}.png`) });
  }
 }
 await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
 await expect(dialog).toHaveCount(0);
});
