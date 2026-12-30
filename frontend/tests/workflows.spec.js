import { expect, test } from '@playwright/test';

const go = (page, name) => page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name, exact: true }).click();
async function openBudgets(page) {
  await go(page, 'Accounts');
  await expect(page.getByRole('region', { name: 'Budgets', exact: true })).toBeVisible();
}

async function enter(page, kind, description, amount, account, destination) {
  await page.getByRole('button', { name: 'New transaction' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('radio', { name: kind, exact: true }).check();
  await dialog.getByLabel('Description').fill(description);
  await dialog.getByLabel('Amount (₹)').fill(amount);
  if (kind === 'Transfer') {
    await dialog.getByLabel('From account').selectOption({ label: account });
    await dialog.getByLabel('To account').selectOption({ label: destination });
  } else {
    await dialog.getByRole('combobox', { name: 'Account', exact: true }).selectOption({ label: account });
    await dialog.getByRole('combobox', { name: 'Category', exact: true }).selectOption({ index: 1 });
  }
  await dialog.getByRole('button', { name: 'Save transaction' }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText(description, { exact: true })).toBeVisible();
}

test('desktop navigation, loading, error and retry', async ({ page }, testInfo) => {
  let request = 0;
  await page.route('**/api/dashboard?*', async (route) => {
    if (request++) return route.continue();
    await new Promise((resolve) => setTimeout(resolve, 450));
    await route.fulfill({ status: 503, json: { error: { message: 'Database busy for this test.' } },
      headers: { 'Access-Control-Allow-Origin': 'http://127.0.0.1:5173' } });
  });
  await page.goto('/');
  await expect(page.getByRole('status').getByText('Loading your data…')).toBeVisible();
  await expect(page.getByRole('alert')).toContainText('Database busy for this test.');
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByRole('heading', { name: 'Category' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('desktop.png'), fullPage: true });
  await page.getByRole('link', { name: 'New transaction', exact: true }).click();
  const entry = page.getByRole('dialog', { name: 'New transaction' });
  await expect(entry.getByLabel('Description')).toBeVisible();
  await entry.getByRole('button', { name: 'Cancel' }).click();
  await expect(page).toHaveURL(/#transactions$/);
  await expect(entry).toBeHidden();
  await go(page, 'Accounts');
  await expect(page.getByRole('region', { name: 'Budgets', exact: true })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Account list', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Cash', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Bank', exact: true })).toBeVisible();
  await expect(page.locator('.sidebar a[href="#settings"]')).toHaveCount(0);
  await page.goto('/#settings');
  await expect(page.getByRole('main').getByText('My Finance', { exact: true })).toBeVisible();
  await expect(page.getByRole('main').getByText('INR', { exact: true })).toBeVisible();
});

test('390px transaction forms validate, save all types, refresh, search, edit and delete while preserving history', async ({ page, request }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/#transactions');
  await page.getByRole('button', { name: 'New transaction' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('button', { name: 'Save transaction' }).click();
  await expect(dialog).toBeVisible();
  expect(await dialog.getByLabel('Description').evaluate((input) => input.validity.valueMissing)).toBe(true);
  await dialog.getByRole('button', { name: 'Cancel' }).click();

  await enter(page, 'Income', 'Browser salary', '100.50', 'Bank');
  await enter(page, 'Expense', 'Browser groceries', '20.25', 'Cash');
  await enter(page, 'Transfer', 'Browser transfer', '25.00', 'Bank', 'Cash');
  await page.reload();
  await expect(page.getByText('Browser transfer', { exact: true })).toBeVisible();
  await go(page, 'Dashboard');
  await expect(page.getByRole('list', { name: 'Category spending' })).toBeVisible();
  await expect(page.getByRole('list', { name: 'Category spending' }).locator('li')).toHaveText('Dining₹20.25');
  await expect(page.getByRole('heading', { name: 'Income vs expenses' })).toHaveCount(0);
  await expect(page.locator('.metric').filter({ hasText: 'Monthly income' })).toContainText('₹100.50');
  await expect(page.locator('.metric').filter({ hasText: 'Monthly expenses' })).toContainText('₹20.25');
  await page.screenshot({ path: testInfo.outputPath('mobile.png'), fullPage: true });
  await go(page, 'Transactions');

  await expect(page.getByRole('button', { name: 'Search', exact: true })).toHaveCount(0);
  const search = page.getByRole('searchbox', { name: 'Search transactions' });
  await search.pressSequentially('groceries');
  await expect(page.getByText('Browser groceries', { exact: true })).toBeVisible();
  await expect(page.getByText('Browser salary', { exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Edit Browser groceries' }).click();
  await dialog.getByLabel('Amount (₹)').fill('21.75');
  await dialog.getByRole('button', { name: 'Review changes' }).click();
  await dialog.getByRole('button', { name: 'Confirm update' }).click();
  await expect(page.getByRole('cell', { name: '−₹21.75' })).toBeVisible();
  const deleteButton = page.getByRole('button', { name: 'Delete Browser groceries', exact: true });
  await expect(deleteButton).toHaveAttribute('title', 'Delete transaction');
  await deleteButton.click();
  await expect(dialog.getByRole('heading', { name: 'Delete this transaction?', exact: true })).toBeVisible();
  await expect(dialog.locator('p.muted')).toHaveCount(0);
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
  await expect(deleteButton).toBeVisible();
  await deleteButton.click();
  const deletion = page.waitForResponse((response) => response.request().method() === 'POST' && /\/api\/transactions\/\d+\/void$/.test(response.url()));
  await dialog.getByRole('button', { name: 'Delete transaction', exact: true }).click();
  const deletionResponse = await deletion;
  expect(deletionResponse.status()).toBe(204);
  const retained = await request.get(deletionResponse.url().replace(/\/void$/, ''));
  expect(retained.status()).toBe(200);
  const retainedEntry = await retained.json();
  expect(retainedEntry.description).toBe('Browser groceries');
  expect(retainedEntry.amount_minor).toBe('2175');
  expect(retainedEntry.voided_at).toBeTruthy();
  await expect(page.getByText('Transaction deleted. History preserved.', { exact: true })).toBeVisible();
  await expect(page.getByText('No transactions found')).toBeVisible();
  await go(page, 'Dashboard');
  await expect(page.locator('.metric-balance')).toContainText('₹100.50');
  await expect(page.locator('.metric').filter({ hasText: 'Monthly expenses' })).toContainText('₹0.00');
  await expect(page.getByText('No expenses recorded this month.')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('accounts and budgets can be created and edited without Archive controls', async ({ page }) => {
  await page.goto('/#accounts?tab=list');
  await page.getByRole('button', { name: 'New account' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Account name').fill('Browser reserve');
  await dialog.getByLabel('Opening balance (₹)').fill('50.00');
  await dialog.getByRole('button', { name: 'Save account' }).click();
  const card = page.locator('.account-summary').filter({ has: page.getByRole('heading', { name: 'Browser reserve', exact: true }) });
  await expect(card).toContainText('₹50.00');
  await card.getByRole('button', { name: 'Edit account' }).click();
  await dialog.getByLabel('Account name').fill('Renamed reserve');
  await dialog.getByRole('button', { name: 'Save account' }).click();
  await expect(page.getByRole('heading', { name: 'Renamed reserve' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Archive', exact: true })).toHaveCount(0);
  await expect(page.getByLabel('Show archived', { exact: true })).toHaveCount(0);

  await expect(page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Budgets', exact: true })).toHaveCount(0);
  await openBudgets(page);
  await expect(page.getByRole('region', { name: 'Budgets', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'New budget' }).click();
  await dialog.getByLabel('Monthly limit (₹)').fill('40.00');
  await dialog.getByRole('button', { name: 'Save budget' }).click();
  await expect(page.getByRole('heading', { name: 'Overall budget' })).toBeVisible();
  await page.getByRole('button', { name: 'Edit limit' }).click();
  await dialog.getByLabel('Monthly limit (₹)').fill('55.00');
  await dialog.getByRole('button', { name: 'Save budget' }).click();
  const overall = page.locator('.budget-summary').filter({ has: page.getByRole('heading', { name: 'Overall budget' }) });
  await expect(overall.locator('.budget-overview-values dd')).toHaveText(['₹55.00', '₹0.00', '₹55.00']);
  await expect(overall.locator('.budget-usage-ring')).toHaveAttribute('aria-label', '0% of limit used');
  await expect(page.getByRole('button', { name: 'Archive', exact: true })).toHaveCount(0);

  await go(page, 'Transactions');
  await enter(page, 'Expense', 'Budget warning example', '20.00', 'Cash');
  await openBudgets(page);
  await page.getByRole('button', { name: 'New budget' }).click();
  await dialog.getByRole('combobox', { name: 'Budget scope' }).selectOption({ label: 'Dining' });
  await dialog.getByLabel('Monthly limit (₹)').fill('12.50');
  await dialog.getByRole('button', { name: 'Save budget' }).click();
  const dining = page.locator('.budget-summary').filter({ has: page.getByRole('heading', { name: 'Dining', exact: true }) });
  await expect(dining.locator('.budget-overview-values dd')).toHaveText(['₹12.50', '₹20.00', '₹7.50']);
  await expect(dining).toHaveClass(/budget-over/);
  await expect(dining.locator('.destructive')).toContainText('₹7.50');
  expect((await dining.boundingBox()).y).toBeGreaterThan((await overall.boundingBox()).y);
  await page.setViewportSize({ width: 390, height: 844 });
  expect((await dining.boundingBox()).y).toBeGreaterThan((await overall.boundingBox()).y);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.setViewportSize({ width: 1280, height: 900 });
  await overall.getByRole('button', { name: 'Edit limit' }).click();
  await dialog.getByLabel('Monthly limit (₹)').fill('15.00');
  await dialog.getByRole('button', { name: 'Save budget' }).click();
  await expect(overall.locator('.budget-overview-values .destructive')).toContainText('₹5.00');

  await go(page, 'Dashboard');
  const budgetCard = page.getByRole('region', { name: 'Over budget this month' });
  await expect(budgetCard.locator(':scope > strong')).toHaveText('₹5.00');
  await expect(budgetCard).toHaveText('Over budget this month₹5.00');
  await expect(budgetCard.locator('progress')).toHaveCount(0);
  await expect(page.locator('.metric-grid > :nth-child(3)')).toContainText('Monthly expenses');
  await expect(page.locator('.metric-grid > :nth-child(4)')).toHaveAttribute('aria-labelledby', 'dashboard-budget-title');
  const expenses = page.locator('.metric').filter({ hasText: 'Monthly expenses' });
  expect((await budgetCard.boundingBox()).y).toBe((await expenses.boundingBox()).y);
  const typography = (locator) => locator.evaluate((element) => {
    const style = getComputedStyle(element);
    return [style.fontFamily, style.fontSize, style.fontWeight];
  });
  expect(await typography(budgetCard.locator(':scope > strong')))
    .toEqual(await typography(expenses.locator(':scope > strong')));
  expect(await typography(budgetCard.locator('.metric-label'))).toEqual(await typography(expenses.locator('.metric-label')));
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(budgetCard).toBeVisible();
  expect((await budgetCard.boundingBox()).y).toBe((await expenses.boundingBox()).y);
  expect((await expenses.boundingBox()).y).toBeGreaterThan((await page.locator('.metric-balance').boundingBox()).y);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('reporting month, transaction deep links and the 320px menu fit', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  const budgetReads = [];
  page.on('request', (request) => {
    const path = new URL(request.url()).pathname;
    if (['/api/budgets', '/api/dashboard/budget-status', '/api/categories/expense'].includes(path)) budgetReads.push(path);
  });
  await page.goto('/');
  const month = page.getByLabel('Reporting month');
  await month.fill('2088-02');
  await page.getByRole('main').getByRole('link', { name: 'Over budget this month', exact: true }).click();
  await expect(month).toHaveValue('2088-02');
  await expect(page.locator('.budget-state').filter({ hasText: 'Not set' })).toBeVisible();
  expect(budgetReads).toEqual(['/api/dashboard/budget-status']);

  await go(page, 'Dashboard');
  await expect(month).toHaveValue('2088-02');
  await expect(page.getByRole('heading', { name: 'Total balance' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Account balances' })).toHaveCount(0);
  await page.goto('/#transactions?month=2088-02');
  const filters = page.getByRole('button', { name: 'Filters (1)', exact: true });
  await expect(filters).toHaveAttribute('aria-expanded', 'false');
  await filters.click();
  await expect(page.getByLabel('From date')).toHaveValue('2088-02-01');
  await expect(page.getByLabel('To date')).toHaveValue('2088-02-29');
  await expect(page.getByRole('button', { name: 'Apply filters', exact: true })).toHaveCount(0);
  const filtered = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname === '/api/transactions' && url.searchParams.get('kind') === 'expense';
  });
  await page.getByRole('combobox', { name: 'Type', exact: true }).selectOption('expense');
  expect((await filtered).ok()).toBe(true);
  await expect(page.getByRole('button', { name: 'Filters (2)', exact: true })).toHaveAttribute('aria-expanded', 'true');
  const search = page.getByRole('searchbox', { name: 'Search transactions' });
  const matchingSearch = (query) => page.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname === '/api/transactions' && (url.searchParams.get('search') ?? '') === query
      && url.searchParams.get('kind') === 'expense' && url.searchParams.get('start') === '2088-02-01'
      && url.searchParams.get('end') === '2088-02-29';
  });
  const searched = matchingSearch('groceries');
  await search.fill('groceries');
  expect((await searched).ok()).toBe(true);
  const cleared = matchingSearch('');
  await page.getByRole('button', { name: 'Clear search', exact: true }).click();
  expect((await cleared).ok()).toBe(true);
  await expect(search).toHaveValue('');
  await expect(search).toBeFocused();
  await expect(page.getByRole('button', { name: 'Filters (2)', exact: true })).toBeVisible();
  await search.fill('rent');
  const reset = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname === '/api/transactions' && url.searchParams.get('search') === 'rent'
      && !['start', 'end', 'kind', 'account_id', 'category_id'].some((key) => url.searchParams.has(key));
  });
  await page.getByRole('button', { name: 'Reset filters', exact: true }).click();
  expect((await reset).ok()).toBe(true);
  await expect(search).toHaveValue('rent');
  await expect(page.getByRole('button', { name: 'Filters', exact: true })).toBeVisible();
  await page.reload();
  await expect(search).toHaveValue('rent');
  await page.getByRole('button', { name: 'Filters', exact: true }).click();
  await expect(page.getByLabel('To date')).toHaveValue('');
  await page.getByRole('combobox', { name: 'Type', exact: true }).selectOption('expense');
  await page.getByRole('combobox', { name: 'Account', exact: true }).selectOption({ label: 'Cash' });

  await page.reload();
  await expect(search).toHaveValue('rent');
  const chips = page.getByRole('list', { name: 'Active filters' });
  await expect(chips.getByRole('button', { name: 'Remove type filter: Expense' })).toBeVisible();
  await expect(chips.getByRole('button', { name: 'Remove account filter: Cash' })).toBeVisible();
  await go(page, 'Dashboard');
  await go(page, 'Transactions');
  await expect(search).toHaveValue('rent');
  await expect(chips.getByRole('listitem')).toHaveCount(2);
  await expect(chips.getByRole('button', { name: 'Remove type filter: Expense' })).toBeVisible();
  await expect(chips.getByRole('button', { name: 'Remove account filter: Cash' })).toBeVisible();

  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  expect(await nav.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
  await nav.getByText('More', { exact: true }).click();
  await nav.getByRole('link', { name: 'Accounts', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Accounts', exact: true })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Budgets', exact: true })).toBeVisible();
  await page.goto('/#budgets');
  const budgetSection = page.getByRole('region', { name: 'Budgets', exact: true });
  await expect(budgetSection.getByRole('button', { name: 'New budget' })).toBeVisible();
  const accountSection = page.getByRole('region', { name: 'Account list', exact: true });
  await expect(page.getByRole('button', { name: 'New account' })).toBeVisible();
  expect((await accountSection.boundingBox()).y).toBeLessThan((await budgetSection.boundingBox()).y);
});

test('transaction date uses the later opening date for a transfer', async ({ page }) => {
  await page.route('**/api/accounts?*', async (route) => {
    const response = await route.fetch();
    const accounts = await response.json();
    const dates = { Bank: '2026-12-01', Cash: '2026-12-11' };
    await route.fulfill({ response, json: accounts.map((account) => ({
      ...account, opening_date: dates[account.name] || account.opening_date,
    })) });
  });
  await page.goto('/#transactions/new');
  const dialog = page.getByRole('dialog');
  const date = dialog.getByLabel('Transaction date');
  await dialog.getByRole('combobox', { name: 'Account', exact: true }).selectOption({ label: 'Bank' });
  await expect(date).toHaveAttribute('min', '2026-12-01');
  await dialog.getByRole('radio', { name: 'Transfer', exact: true }).check();
  await dialog.getByRole('combobox', { name: 'To account', exact: true }).selectOption({ label: 'Cash' });
  await expect(date).toHaveAttribute('min', '2026-12-11');
  await date.fill('2026-12-10');
  expect(await date.evaluate((input) => input.validity.rangeUnderflow)).toBe(true);
  await dialog.getByRole('radio', { name: 'Expense', exact: true }).check();
  await expect(date).toHaveAttribute('min', '2026-12-01');
});

test('appearance syncs across dashboard and Settings and persists on reload', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  await page.goto('/');
  const root = page.locator('html');
  const dark = page.getByRole('button', { name: 'Switch to dark mode' });
  const light = page.getByRole('button', { name: 'Switch to light mode' });
  await expect(root).toHaveAttribute('data-theme', 'light');
  const month = page.getByLabel('Reporting month');
  await expect(dark).toBeVisible();
  await expect(month).toBeVisible();
  const [toggleBox, monthBox] = await Promise.all([dark.boundingBox(), month.boundingBox()]);
  expect(toggleBox.x + toggleBox.width).toBeLessThan(monthBox.x);
  expect(toggleBox.y).toBeLessThan(monthBox.y + monthBox.height);
  expect(monthBox.y).toBeLessThan(toggleBox.y + toggleBox.height);
  await dark.click();
  await expect(root).toHaveAttribute('data-theme', 'dark');
  await expect(page.locator('.chart-card').first()).toHaveCSS('background-color', 'rgb(29, 25, 42)');

  await go(page, 'Transactions');
  await expect(page.locator('.sidebar').getByRole('button', { name: /Switch to .* mode/ })).toHaveCount(0);
  await page.getByRole('button', { name: 'New transaction', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toHaveCSS('background-color', 'rgb(29, 25, 42)');
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await page.getByRole('link', { name: 'Open AI Chat', exact: true }).click();
  await expect(page.getByRole('textbox', { name: 'Your question' })).toHaveCSS('background-color', 'rgb(29, 25, 42)');
  await page.reload();
  await expect(root).toHaveAttribute('data-theme', 'dark');
  await go(page, 'Dashboard');
  await expect(light).toBeVisible();
  expect(await root.evaluate((element) => element.scrollWidth <= window.innerWidth)).toBe(true);

  await page.getByRole('navigation').getByText('More', { exact: true }).click();
  await expect(page.locator('.sidebar a[href="#settings"]')).toHaveCount(0);
  await page.goto('/#settings');
  await expect(page.getByRole('radio', { name: 'Dark', exact: true })).toBeChecked();
  await page.getByRole('radio', { name: 'Light', exact: true }).check();
  await expect(root).toHaveAttribute('data-theme', 'light');
  await page.reload();
  await expect(root).toHaveAttribute('data-theme', 'light');
  await expect(page.getByRole('radio', { name: 'Light', exact: true })).toBeChecked();
});

test('manage categories from the pencil beside the transaction filter', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/#transactions');
  await page.getByRole('button', { name: 'Filters', exact: true }).click();
  const category = page.getByRole('combobox', { name: 'Category', exact: true });
  await page.getByRole('button', { name: 'Manage categories', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Manage categories' });
  const name = dialog.getByLabel('Category name');
  await dialog.getByRole('button', { name: 'Add category', exact: true }).click();
  await name.fill('Browser Pet care');
  await dialog.getByRole('button', { name: 'Create category', exact: true }).click();
  await expect(dialog.getByRole('button', { name: 'Edit Browser Pet care', exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: 'Done' }).click();
  await category.selectOption({ label: 'Browser Pet care' });
  await page.getByRole('button', { name: 'Manage categories', exact: true }).click();
  await dialog.getByRole('button', { name: 'Edit Browser Pet care', exact: true }).click();
  await expect(name).toHaveValue('Browser Pet care');
  await name.fill('Browser Vet care');
  await dialog.getByRole('button', { name: 'Save name', exact: true }).click();
  await expect(dialog.getByRole('button', { name: 'Edit Browser Vet care', exact: true })).toBeVisible();
  await expect(dialog.getByRole('button', { name: /archive/i })).toHaveCount(0);
  await dialog.getByRole('button', { name: 'Done' }).click();
  await expect(category.getByRole('option', { name: 'Browser Vet care', exact: true })).toHaveCount(1);
  await page.getByRole('button', { name: 'New transaction', exact: true }).click();
  const entry = page.getByRole('dialog', { name: 'New transaction' });
  await expect(entry.getByRole('combobox', { name: 'Category', exact: true })).toBeVisible();
  await expect(entry.getByText('Manage expense categories')).toHaveCount(0);
  await expect(entry.getByRole('option', { name: 'Browser Vet care', exact: true })).toHaveCount(1);
});

test('the new transaction pencil manages categories without losing the draft', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/#transactions/new');
  const entry = page.getByRole('dialog', { name: 'New transaction' });
  const description = entry.getByLabel('Description');
  const amount = entry.getByLabel('Amount (₹)');
  const date = entry.getByLabel('Transaction date');
  const note = entry.getByLabel('Note (optional)');
  const account = entry.getByRole('combobox', { name: 'Account', exact: true });
  const category = entry.getByRole('combobox', { name: 'Category', exact: true });
  const editor = page.getByRole('dialog', { name: 'Manage categories' });
  await description.fill('Draft category test');
  await amount.fill('27.50');
  await date.fill('2090-01-15');
  await note.fill('Preserved while editing categories');
  await account.selectOption({ label: 'Cash' });
  await category.selectOption({ label: 'Groceries' });

  await expect(category.getByRole('option', { name: /Manage categories/ })).toHaveCount(0);
  const pencil = entry.getByRole('button', { name: 'Manage categories', exact: true });
  const [selectBox, pencilBox] = await Promise.all([category.boundingBox(), pencil.boundingBox()]);
  expect(pencilBox.x).toBeGreaterThan(selectBox.x + selectBox.width);
  await pencil.click();
  await editor.getByRole('button', { name: 'Edit Groceries', exact: true }).click();
  await expect(editor.getByLabel('Category name')).toHaveValue('Groceries');
  await page.keyboard.press('Escape');
  await expect(editor).toHaveCount(0);
  await expect(pencil).toBeFocused();
  expect(await category.locator('option:checked').textContent()).toBe('Groceries');

  await pencil.click();
  await editor.getByRole('button', { name: 'Add category', exact: true }).click();
  await editor.getByLabel('Category name').fill('Browser draft category');
  await editor.getByRole('button', { name: 'Create category', exact: true }).click();
  await expect(editor).toHaveCount(0);
  await expect(pencil).toBeFocused();
  await expect(description).toHaveValue('Draft category test');
  await expect(amount).toHaveValue('27.50');
  await expect(date).toHaveValue('2090-01-15');
  await expect(note).toHaveValue('Preserved while editing categories');
  expect(await account.locator('option:checked').textContent()).toBe('Cash');
  await expect(category.locator('option:checked')).toHaveText('Browser draft category');
  await entry.getByRole('button', { name: 'Save transaction' }).click();
  await expect(page.getByRole('row').filter({ hasText: 'Draft category test' })).toContainText('Browser draft category');
});

test('category order persists after dragging and keyboard reordering', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/#transactions');
  await page.getByRole('button', { name: 'Filters', exact: true }).click();
  await page.getByRole('combobox', { name: 'Type', exact: true }).selectOption('expense');
  const category = page.getByRole('combobox', { name: 'Category', exact: true });
  const pencil = page.getByRole('button', { name: 'Manage categories', exact: true });
  const [selectBox, pencilBox] = await Promise.all([category.boundingBox(), pencil.boundingBox()]);
  expect(pencilBox.x).toBeGreaterThan(selectBox.x + selectBox.width);
  await pencil.click();
  const editor = page.getByRole('dialog', { name: 'Manage categories' });
  const rows = editor.getByRole('list', { name: 'Expense categories' }).getByRole('listitem');
  const drag = editor.getByRole('button', { name: 'Reorder Groceries', exact: true });
  await drag.scrollIntoViewIfNeeded();
  const handle = await drag.boundingBox();
  const first = await rows.first().boundingBox();
  await page.mouse.move(handle.x + handle.width / 2, handle.y + handle.height / 2);
  await page.mouse.down();
  await page.mouse.move(handle.x + handle.width / 2, first.y + first.height / 2, { steps: 8 });
  await page.mouse.up();
  await expect(rows.first()).toContainText('Groceries');

  await drag.press('ArrowDown');
  await expect(rows.nth(1)).toContainText('Groceries');

  const touch = await page.context().newCDPSession(page);
  await touch.send('Emulation.setTouchEmulationEnabled', { enabled: true });
  const education = editor.getByRole('button', { name: 'Reorder Education', exact: true });
  const touchBox = await education.boundingBox();
  const target = await rows.first().boundingBox();
  const x = Math.round(touchBox.x + touchBox.width / 2);
  const startY = Math.round(touchBox.y + touchBox.height / 2);
  const endY = Math.round(target.y + target.height / 2);
  await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y: startY }] });
  await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x, y: endY }] });
  await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  await expect(rows.first()).toContainText('Education');

  await editor.getByRole('button', { name: 'Done' }).click();
  await expect(category.getByRole('option').nth(1)).toHaveText('Education');
  await page.reload();
  await page.getByRole('button', { name: 'Filters (1)', exact: true }).click();
  await expect(page.getByRole('combobox', { name: 'Type', exact: true })).toHaveValue('expense');
  await expect(category.getByRole('option').nth(1)).toHaveText('Education');
  await page.getByRole('button', { name: 'New transaction', exact: true }).click();
  const entry = page.getByRole('dialog', { name: 'New transaction' });
  await expect(entry.getByRole('combobox', { name: 'Category', exact: true }).getByRole('option').nth(1)).toHaveText('Education');
});

test('Accounts hides archived accounts while preserving their ledger balances', async ({ page, request }) => {
  const api = 'http://127.0.0.1:8018/api';
  const created = await request.post(api + '/accounts', {
    data: { name: 'Archived reserve', kind: 'bank', opening_date: '2020-01-01', opening_balance: '123.45' },
  });
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  expect((await request.post(api + '/accounts/' + id + '/archive')).status()).toBe(204);
  const balances = await request.get(api + '/dashboard/balances?month=2020-01-01');
  expect(balances.status()).toBe(200);
  expect((await balances.json()).account_balances.find((account) => account.id === id)).toMatchObject({
    name: 'Archived reserve', balance_minor: '12345',
  });

  await page.goto('/#accounts?tab=list');
  await expect(page.getByRole('heading', { name: 'Bank', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Archived accounts' })).toHaveCount(0);
  await expect(page.getByText('Archived reserve', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /archive/i })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Edit account' }).first()).toBeVisible();

  await page.goto('/#transactions');
  await page.getByRole('button', { name: 'New transaction' }).click();
  const accounts = page.getByRole('dialog').getByRole('combobox', { name: 'Account', exact: true });
  await expect(accounts.getByRole('option', { name: 'Bank', exact: true })).toHaveCount(1);
  await expect(accounts.getByRole('option', { name: 'Archived reserve', exact: true })).toHaveCount(0);
});

test('future expenses are labeled Scheduled and stay out of actual totals', async ({ page, request }) => {
  const api = 'http://127.0.0.1:8018/api';
  const accounts = await (await request.get(api + '/accounts')).json();
  const categories = await (await request.get(api + '/categories/expense')).json();
  const future = new Date(Date.now() + 2 * 86400000).toISOString().slice(0, 10);
  const month = future.slice(0, 7);
  const summary = () => request.get(api + '/dashboard?month=' + month + '-01').then((response) => response.json());
  const before = await summary();
  const created = await request.post(api + '/transactions/expense', {
    data: { account_id: accounts[0].id, category_id: categories[0].id, transaction_date: future,
      amount: '500.00', description: 'Browser scheduled expense' },
  });
  expect(created.status()).toBe(201);
  const after = await summary();
  expect(after.total_balance_minor).toBe(before.total_balance_minor);
  expect(after.expense_minor).toBe(before.expense_minor);
  expect(after.overall_budget.spent_minor).toBe(before.overall_budget.spent_minor);

  await page.goto('/#transactions?month=' + month);
  const transaction = page.getByRole('row').filter({ hasText: 'Browser scheduled expense' });
  await expect(transaction.getByText('Scheduled', { exact: true })).toBeVisible();

  const voided = await request.post(api + '/transactions/' + (await created.json()).id + '/void', { data: { revision: 1 } });
  expect(voided.status()).toBe(204);
});

for (const width of [1280, 390, 320]) {
 test(`sidebar light theme stays consistent across all pages at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  await page.addInitScript(() => localStorage.setItem('smart-finance-theme', 'light'));
  for (const route of ['dashboard', 'accounts', 'transactions', 'calculator', 'chat', 'settings']) {
   await page.goto('/#' + route);
   await expect(page.locator('.sidebar')).toHaveCSS('background-color', 'rgb(255, 255, 255)');
   await expect(page.locator('.brand-mark')).toHaveCSS('background-color', 'rgb(117, 52, 223)');
   const active = page.getByRole('navigation', { name: 'Main navigation' }).locator('a[aria-current="page"]');
   if (['dashboard', 'accounts', 'transactions', 'calculator'].includes(route)) {
    await expect(active.first()).toHaveCSS('background-color', 'rgb(117, 52, 223)');
   }
   expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  await page.reload();
  await expect(page.locator('.sidebar')).toHaveCSS('background-color', 'rgb(255, 255, 255)');
 });
}

for (const width of [1280, 390, 320]) {
 test(`dark theme uses a shared sidebar cards and controls across every page at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  await page.addInitScript(() => localStorage.setItem('smart-finance-theme', 'dark'));
  for (const route of ['dashboard', 'accounts', 'transactions', 'calculator', 'chat', 'settings']) {
   await page.goto('/#' + route);
   await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
   await expect(page.locator('.sidebar')).toHaveCSS('background-color', 'rgb(29, 25, 42)');
   await expect(page.locator('.sidebar')).toHaveCSS('color', 'rgb(244, 239, 251)');
   await expect(page.locator('.brand-mark')).toHaveCSS('background-color', 'rgb(52, 38, 78)');
   await expect(page.locator('main h1')).toBeVisible();
   const panels = page.locator('main .panel');
   if (await panels.count()) await expect(panels.first()).toHaveCSS('background-color', 'rgb(29, 25, 42)');
   if (route === 'transactions') {
    const search = page.getByRole('searchbox', { name: 'Search transactions' });
    await expect(search).toHaveCSS('background-color', 'rgb(29, 25, 42)');
    await expect(search).toHaveCSS('color', 'rgb(244, 239, 251)');
   }
   if (route === 'chat') await expect(page.getByRole('textbox', { name: 'Your question' })).toHaveCSS('color', 'rgb(244, 239, 251)');
   expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  await page.reload();
  await expect(page.locator('.sidebar')).toHaveCSS('background-color', 'rgb(29, 25, 42)');
  if (width === 320) {
   await page.goto('/#accounts');
   const more = page.locator('.compact-nav');
   await more.locator('summary').click();
   await expect(more.locator(':scope > div')).toHaveCSS('background-color', 'rgb(29, 25, 42)');
   await expect(more.locator('summary')).toHaveCSS('background-color', 'rgb(52, 38, 78)');
  }
 });
}
