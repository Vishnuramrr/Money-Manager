import { expect, test } from '@playwright/test';

const expenses = [
  ['Housing', '1450000'], ['Groceries', '417000'], ['Shopping', '240000'], ['Healthcare', '185000'],
  ['Utilities', '179900'], ['Dining', '135000'], ['Transport', '80000'], ['Education', '5200'],
].map(([category_name, spent_minor], i) => ({ category_id: i + 1, category_name, spent_minor }));
const income = [{ category_id: 21, category_name: 'Salary', spent_minor: '5200000' },
  { category_id: 22, category_name: 'Freelance', spent_minor: '650000' }];
const dashboard = { month_start: '2026-12-01', balance_as_of: '2026-12-28', total_balance_minor: '3157900',
  income_minor: '5850000', expense_minor: '2692100', net_cash_flow_minor: '3157900', expense_breakdown: expenses,
  recent_transactions: [], category_budgets: [], account_balances: [],
  overall_budget: { limit_minor: '2000000', spent_minor: '2692100', remaining_minor: '0', overage_minor: '692100' } };

async function fixture(page) {
  await page.route('**/api/dashboard?*', (route) => route.fulfill({ json: dashboard }));
  await page.route('**/api/dashboard/categories?*', (route) => route.fulfill({ json: income }));
}

for (const width of [1280, 390, 320]) {
  test(`category list shows aligned exact amounts without bars at ${width}px`, async ({ page }, testInfo) => {
    await fixture(page);
    await page.setViewportSize({ width, height: 1000 });
    await page.goto('/#dashboard');
    const chart = page.locator('.category-breakdown-card');
    await expect(chart.getByRole('tab', { name: /^Expenses/ })).toHaveAttribute('aria-selected', 'true');
    await expect(chart.getByRole('tab', { name: /^Expenses/ })).toContainText('₹26,921.00');
    const rows = chart.getByRole('list', { name: 'Category spending' }).getByRole('listitem');
    await expect(rows).toHaveCount(8);
    await expect(rows.locator('.category-share')).toHaveCount(0);
    await expect(chart.getByRole('img', { name: /^Expense category pie:/ })).toBeVisible();
    await expect(chart.locator('.category-summary-pie path')).toHaveCount(8);
    await expect(chart.locator('.pie-callout polyline')).toHaveCount(8);
    await expect(chart.locator('.pie-callout').first()).toContainText('53.9%');
    await expect(chart.locator('.pie-callout').last()).toContainText('0.2%');
    await expect.poll(async () => chart.locator('.category-summary-pie').evaluate((svg) => {
      const view = svg.viewBox.baseVal;
      const boxes = Array.from(svg.querySelectorAll('.pie-callout text')).map((text) => text.getBBox());
      return boxes.every((b) => b.x >= -1 && b.y >= -1 && b.x + b.width <= view.width + 1 && b.y + b.height <= view.height + 1)
        && boxes.every((a, i) => boxes.every((b, j) => i === j || a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y));
    })).toBe(true);
    const [pieBounds, listBounds] = await Promise.all([chart.locator('.category-pie-visual').boundingBox(), chart.getByRole('list', { name: 'Category spending' }).boundingBox()]);
    if (width === 1280) expect(pieBounds.x + pieBounds.width).toBeLessThan(listBounds.x);
    else expect(pieBounds.y + pieBounds.height).toBeLessThan(listBounds.y);
    const pieColors = await chart.locator('.category-summary-pie path').evaluateAll((elements) => elements.map((element) => getComputedStyle(element).fill));
    const legendColors = await rows.locator('.category-legend-label i').evaluateAll((elements) => elements.map((element) => getComputedStyle(element).backgroundColor));
    expect(pieColors).toEqual(legendColors);
    const lineColors = await chart.locator('.pie-callout polyline').evaluateAll((elements) => elements.map((element) => getComputedStyle(element).stroke));
    expect(lineColors).toEqual(pieColors);
    await expect(rows.first()).toHaveText('Housing₹14,500.00');
    await expect(rows.last()).toHaveText('Education₹52.00');
    for (const row of await rows.all()) {
      await expect(row.locator('.category-legend-label')).toBeVisible();
      await expect(row.locator('strong')).toBeVisible();
      await expect(row.locator('.category-bar')).toHaveCount(0);
    }
    const bars = await rows.locator('.category-bar > span').evaluateAll((elements) => elements.map((element) => element.getBoundingClientRect().width));
    expect(bars.every((value, i) => i === 0 || value <= bars[i - 1])).toBe(true);
    const amountEdges = await rows.locator('strong').evaluateAll((elements) => elements.map((element) => element.getBoundingClientRect().right));
    expect(Math.max(...amountEdges) - Math.min(...amountEdges)).toBeLessThan(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath('category-list-light.png'), fullPage: true });
    await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await expect(rows.first().locator('.category-legend-label')).toHaveCSS('color', 'rgb(244, 239, 251)');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath('category-list-dark.png'), fullPage: true });
  });
}

test('income tab uses ledger categories and keyboard tabs switch back to expenses', async ({ page }) => {
  await fixture(page);
  let incomeCalls = 0;
  page.on('request', (request) => { if (request.url().includes('/dashboard/categories?') && request.url().includes('kind=income')) incomeCalls++; });
  await page.goto('/#dashboard');
  const chart = page.locator('.category-breakdown-card');
  const expensesTab = chart.getByRole('tab', { name: /^Expenses/ });
  await expect(expensesTab).toBeVisible();
  expect(incomeCalls).toBe(0);
  await expensesTab.focus();
  await page.keyboard.press('ArrowLeft');
  await expect(chart.getByRole('tab', { name: /^Income/ })).toHaveAttribute('aria-selected', 'true');
  await expect(chart.getByRole('tab', { name: /^Income/ })).toContainText('₹58,500.00');
  await expect(chart.getByRole('list', { name: 'Category income' })).toContainText('Salary₹52,000.00');
  await expect(chart.locator('.category-breakdown-list li')).toHaveCount(2);
  await expect(chart.getByRole('img', { name: /^Income category pie:/ })).toBeVisible();
  expect(incomeCalls).toBe(1);
  await page.keyboard.press('ArrowRight');
  await expect(expensesTab).toHaveAttribute('aria-selected', 'true');
  await expect(chart.locator('.category-breakdown-list li')).toHaveCount(8);
});

test('income loading failures retry safely and empty income has a clear message', async ({ page }) => {
  await fixture(page);
  let attempts = 0;
  await page.route('**/api/dashboard/categories?*', (route) => attempts++
    ? route.fulfill({ json: [] })
    : route.fulfill({ status: 503, json: { error: { message: 'Income categories unavailable.' } } }));
  await page.goto('/#dashboard');
  const chart = page.locator('.category-breakdown-card');
  await chart.getByRole('tab', { name: /^Income/ }).click();
  await expect(chart.getByRole('alert')).toContainText('Income categories unavailable.');
  await chart.getByRole('button', { name: 'Try again' }).click();
  await expect(chart.getByText('No income recorded this month.', { exact: true })).toBeVisible();
  await chart.getByRole('tab', { name: /^Expenses/ }).click();
  await expect(chart.locator('.category-breakdown-list li')).toHaveCount(8);
});


test('pie hover and keyboard focus highlight the slice and show its amount without a percentage or focus box', async ({ page }) => {
  await fixture(page);
  await page.goto('/#dashboard');
  const chart = page.locator('.category-breakdown-card');
  const slices = chart.locator('.pie-slice');
  const tooltip = chart.locator('.pie-slice-tooltip');
  await slices.first().hover();
  await expect(slices.first()).toHaveClass(/is-active/);
  const callout = chart.locator('.pie-callout.is-active');
  await expect(callout).toHaveCount(1);
  await expect(callout).toContainText('Housing');
  await expect(callout.locator('.pie-callout-share')).toHaveText('53.9%');
  await expect(callout.locator('text')).toHaveCSS('font-weight', '800');
  await expect(callout.locator('.pie-callout-share')).toHaveCSS('font-weight', '800');
  await expect(callout.locator('polyline')).toHaveAttribute('stroke-width', '2');
  await expect(slices.first()).toHaveCSS('outline-style', 'none');
  await expect(slices.nth(1)).toHaveAttribute('opacity', '0.3');
  await expect(tooltip).toContainText('Housing');
  await expect(tooltip).toContainText('₹14,500.00');
  await expect(tooltip).not.toContainText('%');
  await expect(tooltip).toContainText('₹14,500.00');
  await slices.nth(1).hover();
  await expect(callout).toHaveCount(1);
  await expect(callout).toContainText('Groceries');
  await expect(callout.locator('.pie-callout-share')).toHaveText('15.5%');
  await expect(chart.locator('.pie-callout').first()).toHaveAttribute('opacity', '0.45');
  await chart.getByRole('heading', { name: 'Category' }).hover();
  await expect(chart.locator('.pie-callout.is-active')).toHaveCount(0);
  await expect(tooltip).toHaveCount(0);
  await slices.first().focus();
  await expect(tooltip).toContainText('₹14,500.00');
  await expect(tooltip).not.toContainText('%');
  await slices.first().press('Escape');
  await expect(tooltip).toHaveCount(0);
  await expect(chart.locator('.pie-slice.is-active')).toHaveCount(0);
});

test.describe('touch pie interaction', () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  test('tap highlights a category and shows its amount until dismissed', async ({ page }) => {
    await fixture(page);
    await page.goto('/#dashboard');
    const slice = page.locator('.pie-slice').first();
    await slice.tap();
    await expect(slice).toHaveClass(/is-active/);
    const callout = page.locator('.pie-callout.is-active');
    await expect(callout).toHaveCount(1);
    await expect(callout).toContainText('Housing');
    await expect(callout.locator('.pie-callout-share')).toHaveText('53.9%');
    await expect(callout.locator('text')).toHaveCSS('font-weight', '800');
    await expect(callout.locator('.pie-callout-share')).toHaveCSS('font-weight', '800');
    await expect(page.locator('.pie-slice-tooltip')).toContainText('₹14,500.00');
    await expect(page.locator('.pie-slice-tooltip')).not.toContainText('%');
    await expect(slice).toHaveCSS('outline-style', 'none');
    await page.getByRole('heading', { name: 'Category' }).tap();
    await expect(page.locator('.pie-slice-tooltip')).toHaveCount(0);
  });
});

test('category rows highlight the matching slice by hover and keyboard in both tabs', async ({ page }) => {
  await fixture(page);
  await page.goto('/#dashboard');
  const chart = page.locator('.category-breakdown-card');
  const rows = chart.locator('.category-row-button');
  await rows.first().hover();
  await expect(rows.first()).toHaveAttribute('aria-pressed', 'true');
  await expect(chart.locator('.pie-slice.is-active')).toHaveAttribute('aria-label', /Housing/);
  await expect(chart.locator('.pie-callout.is-active')).toContainText('Housing');
  await rows.nth(1).focus();
  await rows.nth(1).press('Enter');
  await expect(chart.locator('.pie-slice.is-active')).toHaveAttribute('aria-label', /Groceries/);
  await expect(chart.locator('.pie-slice-tooltip')).toContainText('₹4,170.00');
  await rows.nth(1).press('Escape');
  await expect(chart.locator('.pie-slice.is-active')).toHaveCount(0);
  await chart.getByRole('tab', { name: /^Income/ }).click();
  await expect(rows).toHaveCount(2);
  await expect(chart.locator('.pie-slice.is-active')).toHaveCount(0);
  await rows.last().click();
  await expect(chart.locator('.pie-slice.is-active')).toHaveAttribute('aria-label', /Freelance/);
  await expect(chart.locator('.pie-slice-tooltip')).toContainText('₹6,500.00');
});

test.describe('touch category list interaction', () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  test('tapping category name or amount selects its slice and outside tap dismisses', async ({ page }) => {
    await fixture(page);
    await page.goto('/#dashboard');
    const chart = page.locator('.category-breakdown-card');
    const rows = chart.locator('.category-row-button');
    await rows.first().locator('.category-legend-label').tap();
    await expect(rows.first()).toHaveAttribute('aria-pressed', 'true');
    await expect(chart.locator('.pie-slice.is-active')).toHaveAttribute('aria-label', /Housing/);
    await expect(chart.locator('.pie-callout.is-active')).toContainText('53.9%');
    await rows.nth(1).locator('strong').tap();
    await expect(chart.locator('.pie-slice.is-active')).toHaveAttribute('aria-label', /Groceries/);
    await expect(chart.locator('.pie-slice-tooltip')).toContainText('₹4,170.00');
    await chart.getByRole('heading', { name: 'Category' }).tap();
    await expect(chart.locator('.pie-slice.is-active')).toHaveCount(0);
  });
});

test('clicked category stays visibly selected after the pointer moves away', async ({ page }) => {
 await fixture(page);
 await page.goto('/#dashboard');
 const chart = page.locator('.category-breakdown-card');
 const row = chart.locator('.category-row-button').first();
 await row.click();
 await chart.getByRole('heading', { name: 'Category', exact: true }).hover();
 const slice = chart.locator('.pie-slice.is-active');
 await expect(slice).toHaveAttribute('aria-label', /Housing/);
 await expect(slice).toHaveAttribute('stroke-width', '4');
 await expect(slice).toHaveAttribute('transform', /translate/);
 await expect(row).toHaveAttribute('aria-pressed', 'true');
 await expect(row).toHaveCSS('border-top-color', 'rgb(77, 54, 139)');
 await page.getByRole('heading', { name: 'Financial overview', exact: true }).click();
 await expect(chart.locator('.pie-slice.is-active')).toHaveCount(0);
});
