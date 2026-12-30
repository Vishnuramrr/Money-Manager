import { expect, test } from '@playwright/test';
async function calculator(page) {
 await page.goto('/#calculator');
 const panel = page.getByRole('region', { name: 'Calculator', exact: true });
 await expect(panel).toBeVisible();
 return panel;
}
async function enter(panel, digits) {
 for (const digit of digits) await panel.getByRole('button', { name: digit === '.' ? 'Decimal point' : digit, exact: true }).click();
}
test('standalone calculator performs exact decimal operations without ledger requests', async ({ page }) => {
 const panel = await calculator(page);
 const writes = [];
 page.on('request', request => { if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(request.method())) writes.push(request.url()); });
 const display = panel.getByLabel('Calculator display');
 await enter(panel, '0.10'); await panel.getByRole('button', { name: 'Add', exact: true }).click();
 await enter(panel, '0.20'); await panel.getByRole('button', { name: 'Equals', exact: true }).click();
 await expect(display).toHaveText('0.30');
 for (const [left, operation, right, expected] of [['10', 'Subtract', '12', '-2'], ['12.50', 'Multiply', '3', '37.50'], ['1', 'Divide', '8', '0.13']]) {
  await panel.getByRole('button', { name: 'Clear', exact: true }).click();
  await enter(panel, left); await panel.getByRole('button', { name: operation, exact: true }).click();
  await enter(panel, right); await panel.getByRole('button', { name: 'Equals', exact: true }).click();
  await expect(display).toHaveText(expected);
 }
 await expect(page.locator('.transaction-history')).toHaveCount(0);
 expect(writes).toEqual([]);
});
test('calculator handles zero division backspace and clear', async ({ page }) => {
 const panel = await calculator(page);
 await enter(panel, '123'); await panel.getByRole('button', { name: 'Backspace', exact: true }).click();
 await expect(panel.getByLabel('Calculator display')).toHaveText('12');
 await panel.getByRole('button', { name: 'Change sign', exact: true }).click();
 await expect(panel.getByLabel('Calculator display')).toHaveText('-12');
 await panel.getByRole('button', { name: 'Divide', exact: true }).click(); await enter(panel, '0');
 await panel.getByRole('button', { name: 'Equals', exact: true }).click();
 await expect(panel.getByRole('alert')).toHaveText('Cannot divide by zero.');
 await panel.getByRole('button', { name: 'Clear', exact: true }).click();
 await expect(panel.getByLabel('Calculator display')).toHaveText('0');
 await expect(panel.getByRole('alert')).toHaveCount(0);
});
test('calculator keyboard and chained operations remain exact', async ({ page }) => {
 const panel = await calculator(page);
 const display = panel.getByLabel('Calculator display');
 await display.focus();
 for (const key of ['2', '+', '3', '*', '4', 'Enter']) await display.press(key);
 await expect(display).toHaveText('20');
 await display.press('Escape');
 for (const key of ['9', '.', '9', '9', '+', '0', '.', '0', '1', 'Enter']) await display.press(key);
 await expect(display).toHaveText('10');
});
test('calculator fits desktop and mobile in light and dark themes', async ({ page }, info) => {
 const panel = await calculator(page);
 for (const width of [1280, 390, 320]) {
  await page.setViewportSize({ width, height: 900 });
  for (const theme of ['light', 'dark']) {
   await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
   await expect(panel.getByRole('button', { name: 'Equals', exact: true })).toBeVisible();
   const [card, container] = await Promise.all([panel.boundingBox(), page.locator('.calculator-page').boundingBox()]);
   expect(Math.abs(card.x + card.width / 2 - container.x - container.width / 2)).toBeLessThan(1);
   expect(card.width / container.width).toBeCloseTo(width > 850 ? .7 : 1, 2);
   await expect(panel.getByRole('button', { name: 'Equals', exact: true })).toHaveCSS('min-height', width > 600 ? '60px' : '54px');
   expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
   await panel.screenshot({ path: info.outputPath(`calculator-${width}-${theme}.png`) });
  }
 }
});

test('sidebar Calculator below Transactions opens a separate compact calculator page', async ({ page }) => {
 for (const width of [1280, 390, 320]) {
  await page.setViewportSize({ width, height: 900 });
  await page.goto('/#transactions');
  await expect(page.getByRole('region', { name: 'Calculator', exact: true })).toHaveCount(0);
  const navigation = page.getByRole('navigation', { name: 'Main navigation' });
  const shortcut = navigation.getByRole('link', { name: 'Calculator', exact: true });
  await expect(shortcut.locator('xpath=preceding-sibling::a[1]')).toHaveText('Transactions');
  await shortcut.click();
  await expect(page).toHaveURL(/#calculator$/);
  await expect(shortcut).toHaveAttribute('aria-current', 'page');
  const panel = page.getByRole('region', { name: 'Calculator', exact: true });
  await expect(panel).toBeInViewport();
  await expect(panel.getByLabel('Calculator display')).toBeFocused();
  await expect(panel.locator('.calculator-header')).toHaveCSS('background-color', 'rgb(96, 35, 184)');
  await expect(panel).toHaveCSS('border-radius', '20px');
  const pageBounds = await page.locator('.calculator-page').boundingBox();
  expect((await panel.boundingBox()).width / pageBounds.width).toBeCloseTo(width > 850 ? .7 : 1, 2);
  await expect(page.locator('.transaction-history')).toHaveCount(0);
 }
});
test('standalone calculator needs no ledger requests and survives a page refresh', async ({ page }) => {
 const requests = [];
 page.on('request', request => { if (request.url().includes('/api/')) requests.push(request.url()); });
 await page.goto('/#calculator');
 const display = page.getByLabel('Calculator display');
 await expect(display).toBeFocused();
 await display.press('2'); await display.press('+'); await display.press('3'); await display.press('Enter');
 await expect(display).toHaveText('5');
 await page.reload();
 await expect(page.getByRole('heading', { name: 'Calculator', exact: true, level: 1 })).toBeVisible();
 await expect(display).toBeFocused();
 expect(requests).toEqual([]);
});

test('physical numeric keypad continues working after clicking a calculator key', async ({ page }) => {
 const panel = await calculator(page);
 const display = panel.getByLabel('Calculator display');
 await panel.getByRole('button', { name: '1', exact: true }).click();
 await page.keyboard.press('Numpad2');
 await expect(display).toHaveText('12');
 await page.keyboard.press('NumpadAdd');
 await page.keyboard.press('Numpad3');
 await page.keyboard.press('NumpadEnter');
 await expect(display).toHaveText('15');
 await panel.getByRole('button', { name: 'Clear', exact: true }).click();
 await page.keyboard.press('8');
 await page.keyboard.press('+');
 await page.keyboard.press('2');
 await page.keyboard.press('Enter');
 await expect(display).toHaveText('10');
});
test('numbers work with keypad buttons focused and native keyboard button activation is preserved', async ({ page }) => {
 const panel = await calculator(page);
 const display = panel.getByLabel('Calculator display');
 const five = panel.getByRole('button', { name: '5', exact: true });
 await five.focus(); await five.press('Enter');
 await expect(display).toHaveText('5');
 await five.focus(); await five.press('Numpad2');
 await expect(display).toHaveText('52');
 await panel.getByRole('button', { name: 'Add', exact: true }).click();
 await panel.getByRole('button', { name: '3', exact: true }).click();
 await page.keyboard.press('Enter');
 await expect(display).toHaveText('55');
});
