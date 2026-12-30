import { expect, test } from '@playwright/test';
function fixture(periods = 1) {
  return { series: Array.from({ length: periods }, (_, i) => ({ month: new Date(Date.UTC(2026, 12 - periods + i, 1)).toISOString().slice(0, 10), income_minor: i === periods - 1 ? '5850000' : '500025', expense_minor: i === periods - 1 ? '2692100' : '20000', partial: i === periods - 1 })), expense_flags: [], budget_alerts: [] };
}
test('monthly bars use green income red expenses and one month label on desktop and mobile', async ({ page }) => {
  await page.route('**/api/insights?*', route => route.fulfill({ json: fixture() }));
  await page.goto('/#dashboard');
  const chart = page.getByRole('region', { name: 'Monthly overview', exact: true });
  await expect(chart.getByRole('img', { name: 'Monthly income and expense bar chart' })).toBeVisible();
  await expect(chart.locator('.monthly-income-bar')).toHaveAttribute('fill', '#10B981');
  await expect(chart.locator('.monthly-expense-bar')).toHaveAttribute('fill', '#F43F5E');
  await expect(chart.locator('.monthly-bar-target')).toHaveCount(1);
  await expect(chart.locator('.trend-month')).toHaveText(['Dec']);
  await expect(chart.locator('.daily-cashflow-key')).toHaveText('IncomeExpenses');
  await expect(chart.locator('.monthly-bar-amount')).toHaveText(['₹58,500.00', '₹26,921.00']);
  const amounts = await chart.locator('.monthly-bar-amount').evaluateAll(nodes => nodes.map(node => ({ x: Number(node.getAttribute('x')), y: Number(node.getAttribute('y')) })));
  const bars = await chart.locator('.monthly-income-bar, .monthly-expense-bar').evaluateAll(nodes => nodes.map(node => Number(node.getAttribute('y'))));
  amounts.forEach((amount, index) => expect(amount.y).toBeLessThan(bars[index]));
  await expect(chart.locator('.trend-selection')).toHaveCount(0);
  const legend = await chart.locator('.daily-cashflow-key').boundingBox();
  const graph = await chart.locator('svg').boundingBox();
  expect(legend.y + legend.height).toBeLessThanOrEqual(graph.y);
  const incomeHeight = Number(await chart.locator('.monthly-income-bar').getAttribute('height'));
  const expenseHeight = Number(await chart.locator('.monthly-expense-bar').getAttribute('height'));
  expect(incomeHeight / expenseHeight).toBeCloseTo(58500 / 26921, 4);
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(chart.locator('.monthly-income-bar')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
});
test('monthly bars honour period selection and reveal exact values by keyboard and tap', async ({ page }) => {
  const requested = [];
  await page.route('**/api/insights?*', route => {
    const period = Number(new URL(route.request().url()).searchParams.get('months'));
    requested.push(period); return route.fulfill({ json: fixture(period) });
  });
  await page.goto('/#dashboard');
  const chart = page.getByRole('region', { name: 'Monthly overview', exact: true });
  const select = page.getByRole('combobox', { name: 'Spending trend period' });
  await expect(select).toHaveValue('1');
  await expect(chart.locator('.monthly-bar-target')).toHaveCount(1);
  for (const period of [3, 6, 12, 1]) {
    await select.selectOption(String(period));
    await expect(chart.locator('.monthly-bar-target')).toHaveCount(period);
    await expect(chart.locator('.monthly-income-bar')).toHaveCount(period);
    await expect(chart.locator('.monthly-expense-bar')).toHaveCount(period);
    if (period > 1) {
      await chart.locator('.monthly-bar-target').first().focus();
      await expect(chart.locator('.monthly-bar-selection')).toContainText('₹5,000.25');
      await expect(chart.locator('.monthly-bar-selection')).toContainText('₹200.00');
    }
    await chart.locator('.monthly-bar-target').last().click();
    await expect(chart.locator('.monthly-bar-selection')).toContainText('₹26,921.00');
    await expect(chart.locator('.monthly-bar-selection')).toContainText('Partial');
  }
  expect(requested).toEqual([1, 3, 6, 12, 1]);
});
test('zero empty and large monthly figures remain exact', async ({ page }) => {
  const data = fixture(); data.series[0].expense_minor = '0';
  await page.route('**/api/insights?*', route => route.fulfill({ json: data }));
  await page.goto('/#dashboard');
  const chart = page.getByRole('region', { name: 'Monthly overview', exact: true });
  await expect(chart.locator('.monthly-expense-bar')).toHaveAttribute('height', '0');
  data.series[0].expense_minor = '9007199254740993'; await page.reload();
  await expect(chart.locator('.monthly-bar-selection')).toContainText('₹9,00,71,99,25,47,409.93');
  expect(Number(await chart.locator('.monthly-expense-bar').getAttribute('height'))).toBeGreaterThan(0);
  data.series = []; await page.reload();
  await expect(chart).toContainText('No monthly data');
});
test('Accounts no longer shows the backup and restore section', async ({ page }) => {
  await page.goto('/#accounts');
  await expect(page.getByRole('heading', { name: 'Accounts', exact: true })).toBeVisible();
  await expect(page.getByText('Backup & restore', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Download ledger backup' })).toHaveCount(0);
});

test('Accounts month picker sits beside New account and still changes the budget month', async ({ page }) => {
  await page.goto('/#accounts');
  const picker = page.getByLabel('Reporting month', { exact: true });
  await expect(picker).toHaveCount(1);
  const heading = page.locator('.accounts-overview .page-title');
  await expect(heading.getByLabel('Reporting month')).toBeVisible();
  await expect(heading.getByRole('button', { name: 'New account' })).toBeVisible();
  const response = page.waitForResponse(r => r.url().includes('/dashboard/budget-status?') && new URL(r.url()).searchParams.get('month') === '2026-11-01');
  await picker.fill('2026-11');
  expect((await response).ok()).toBe(true);
  await expect(picker).toHaveValue('2026-11');
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(picker).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
});
