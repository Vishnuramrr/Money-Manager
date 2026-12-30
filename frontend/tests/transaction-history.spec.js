import { expect, test } from '@playwright/test';

const entries = [
  { id: 101, kind: 'expense', account_id: 1, category_id: 1, amount_minor: '92000', transaction_date: '2026-12-28', description: 'Fruit and vegetables', category_name: 'Groceries', account_name: 'Reference Bank', destination_account_name: null, voided_at: null, revision: 1, note: null },
  { id: 102, kind: 'income', account_id: 1, category_id: 1, amount_minor: '650000', transaction_date: '2026-12-15', description: 'Freelance project', category_name: 'Freelance', account_name: 'Reference Bank', destination_account_name: null, voided_at: null, revision: 1, note: null },
  { id: 103, kind: 'transfer', account_id: 1, destination_account_id: 2, amount_minor: '25000', transaction_date: '2026-12-12', description: 'Cash withdrawal', category_name: null, account_name: 'Reference Bank', destination_account_name: 'Cash', voided_at: null, revision: 1, note: null },
];

for (const width of [1280, 390, 320]) {
  test(`reference transaction rows stay readable at ${width}px in both themes`, async ({ page }, testInfo) => {
    await page.route('**/api/transactions?*', (route) => route.fulfill({ json: { items: entries, next_cursor: null } }));
    await page.setViewportSize({ width, height: 950 });
    await page.goto('/#transactions?month=2026-12');
    const table = page.getByRole('region', { name: 'Transaction table', exact: true });
    await expect(table).toBeVisible();
    await expect(page.locator('.history-period')).toHaveCount(0);
    if (width === 1280) await expect(table.getByRole('columnheader')).toHaveText(['Date', 'Transaction', 'Category', 'Account', 'Amount', 'Actions']);
    const expense = table.getByRole('row').filter({ hasText: 'Fruit and vegetables' });
    await expect(expense.getByText('Groceries', { exact: true })).toBeVisible();
    await expect(expense.getByText('Reference Bank', { exact: true })).toBeVisible();
    await expect(expense.getByRole('cell', { name: '−₹920.00', exact: true })).toBeVisible();
    await expect(expense.locator('time')).toHaveAttribute('datetime', '2026-12-28');
    await expect(expense.locator('time')).toContainText('2026');
    await expect(expense.getByRole('button', { name: 'Edit Fruit and vegetables', exact: true })).toHaveText('');
    await expect(expense.getByRole('button', { name: 'Delete Fruit and vegetables', exact: true })).toHaveText('');
    await expect(table.getByRole('cell', { name: '+₹6,500.00', exact: true })).toBeVisible();
    await expect(table.getByText('Account transfer', { exact: true })).toBeVisible();
    await expect(table.getByText('To Cash', { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath('history-light.png'), fullPage: true });
    await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await expect(expense.locator('.history-category-label')).toHaveCSS('color', 'rgb(134, 239, 172)');
    await expect(expense.locator('td').first()).toHaveCSS('background-color', 'rgb(29, 25, 42)');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath('history-dark.png'), fullPage: true });
  });
}

test('reference row actions keep edit and delete confirmation behavior', async ({ page }) => {
  await page.route('**/api/transactions?*', (route) => route.fulfill({ json: { items: [entries[0]], next_cursor: null } }));
  const writes = [];
  page.on('request', (request) => { if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(request.method())) writes.push(request.url()); });
  await page.goto('/#transactions');
  const editButton = page.getByRole('button', { name: 'Edit Fruit and vegetables', exact: true });
  const deleteButton = page.getByRole('button', { name: 'Delete Fruit and vegetables', exact: true });
  await expect(editButton).toHaveText('');
  await expect(deleteButton).toHaveText('');
  await expect(editButton.locator('svg')).toHaveClass(/lucide-pencil/);
  await expect(deleteButton.locator('svg')).toHaveClass(/lucide-trash2/);
  await expect(editButton).toHaveAttribute('title', 'Edit transaction');
  await expect(deleteButton).toHaveAttribute('title', 'Delete transaction');
  await editButton.click();
  const edit = page.getByRole('dialog', { name: 'Edit transaction', exact: true });
  await expect(edit.getByLabel('Amount (₹)')).toHaveValue('920.00');
  await edit.getByRole('button', { name: 'Cancel', exact: true }).click();
  await page.getByRole('button', { name: 'Delete Fruit and vegetables', exact: true }).click();
  const confirmation = page.getByRole('dialog', { name: 'Delete this transaction?', exact: true });
  await expect(confirmation.getByRole('button', { name: 'Delete transaction', exact: true })).toBeVisible();
  await expect(confirmation.locator('p.muted')).toHaveCount(0);
  await confirmation.getByRole('button', { name: 'Cancel', exact: true }).click();
  expect(writes).toEqual([]);
});

test('reference table pagination still fetches later pages', async ({ page }) => {
  await page.route('**/api/transactions?*', (route) => {
    const cursor = new URL(route.request().url()).searchParams.get('cursor');
    return route.fulfill({ json: cursor ? { items: [entries[1]], next_cursor: null } : { items: [entries[0]], next_cursor: '2026-12-28:101' } });
  });
  await page.goto('/#transactions');
  await expect(page.getByRole('button', { name: 'Previous', exact: true })).toBeDisabled();
  await page.getByRole('button', { name: 'Next', exact: true }).click();
  await expect(page.getByText('Page 2', { exact: true })).toBeVisible();
  await expect(page.getByRole('cell', { name: '+₹6,500.00', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeDisabled();
  await page.getByRole('button', { name: 'Previous', exact: true }).click();
  await expect(page.getByText('Fruit and vegetables', { exact: true })).toBeVisible();
});
