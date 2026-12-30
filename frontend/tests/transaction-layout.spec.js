import { expect, test } from '@playwright/test';

for (const width of [1280, 390, 320]) {
  test(`new transaction reference layout fits ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/#transactions/new');
    const dialog = page.getByRole('dialog', { name: 'New transaction', exact: true });
    const amount = dialog.getByRole('textbox', { name: 'Amount (₹)', exact: true });
    await expect(dialog).toHaveClass('transaction-dialog');
    await expect(dialog.locator('.dialog-head')).toHaveCSS('background-color', 'rgb(96, 35, 184)');
    await expect(dialog.getByRole('radio', { name: 'Expense', exact: true })).toBeChecked();
    await expect(amount).toHaveAttribute('placeholder', '0.00');
    await expect(amount).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
    await expect(amount).toHaveCSS('color', 'rgb(255, 255, 255)');
    await expect(dialog.getByRole('button', { name: 'Manage categories', exact: true })).toHaveText('Edit');
    const bounds = await dialog.boundingBox();
    expect(bounds.x).toBeGreaterThanOrEqual(0);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
    expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
    if (width === 1280) {
      const [description, date, account] = await Promise.all([
        dialog.getByLabel('Description').boundingBox(), dialog.getByLabel('Transaction date').boundingBox(),
        dialog.getByRole('combobox', { name: 'Account', exact: true }).boundingBox(),
      ]);
      expect(Math.abs(date.y - account.y)).toBeLessThan(2);
      expect(description.width).toBeGreaterThan(date.width * 1.8);
    }
    await page.screenshot({ path: testInfo.outputPath('new-transaction.png'), fullPage: true });
    await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await expect(dialog).toHaveCSS('background-color', 'rgb(29, 25, 42)');
    await expect(amount).toHaveCSS('color', 'rgb(255, 255, 255)');
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
    await expect(dialog).toBeHidden();
  });
}

test('hero amount stays associated with the form, validates and survives type changes', async ({ page }) => {
  await page.goto('/#transactions/new');
  const dialog = page.getByRole('dialog', { name: 'New transaction', exact: true });
  const amount = dialog.getByLabel('Amount (₹)');
  await expect(amount).toBeVisible();
  expect(await amount.evaluate((input) => input.validity.valueMissing)).toBe(true);
  await amount.fill('1234.56');
  await dialog.getByLabel('Description').fill('Preserved draft');
  await dialog.getByRole('radio', { name: 'Transfer', exact: true }).check();
  await expect(dialog.getByLabel('To account')).toBeVisible();
  await expect(amount).toHaveValue('1234.56');
  await dialog.getByRole('radio', { name: 'Income', exact: true }).check();
  await expect(dialog.getByLabel('Description')).toHaveValue('Preserved draft');
  await expect(amount).toHaveValue('1234.56');
  const values = await dialog.locator('form').evaluate((form) => Object.fromEntries(new FormData(form)));
  expect(values.amount).toBe('1234.56');
  expect(values).not.toHaveProperty('transaction-kind');
  await amount.fill('1.234');
  await expect(amount).toHaveValue('1234.56');
  await expect(dialog.getByRole('alert')).toHaveText('Use digits and at most two decimal places.');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
});


async function seedEditEntry(request, kind, description) {
  const base = 'http://127.0.0.1:8018/api';
  const accounts = await (await request.get(base + '/accounts')).json();
  const cash = accounts.find((account) => account.name === 'Cash').id;
  const bank = accounts.find((account) => account.name === 'Bank').id;
  const categories = kind === 'transfer' ? [] : await (await request.get(base + '/categories/' + kind)).json();
  const body = { account_id: cash, amount: '42.50', transaction_date: '2090-01-15', description, note: 'Existing note' };
  if (kind === 'transfer') body.destination_account_id = bank;
  else body.category_id = categories[0].id;
  const response = await request.post(base + '/transactions/' + kind, { data: body });
  expect(response.status()).toBe(201);
  return { id: (await response.json()).id, body };
}

async function discardEditEntry(request, id) {
  const url = 'http://127.0.0.1:8018/api/transactions/' + id;
  const entry = await (await request.get(url)).json();
  const response = await request.post(url + '/void', { data: { revision: entry.revision } });
  expect(response.status()).toBe(204);
}

async function openEdit(page, description) {
  await page.goto('/#transactions');
  await page.getByRole('searchbox', { name: 'Search transactions' }).fill(description);
  await page.getByRole('button', { name: 'Edit ' + description, exact: true }).click();
  return page.getByRole('dialog', { name: 'Edit transaction', exact: true });
}

for (const width of [1280, 390, 320]) {
  test(`edit transaction shares reference layout and preserves values at ${width}px`, async ({ page, request }) => {
    const description = 'Edit layout fixture ' + width;
    const fixture = await seedEditEntry(request, 'expense', description);
    try {
      await page.setViewportSize({ width, height: 900 });
      const dialog = await openEdit(page, description);
      await expect(dialog).toHaveClass('transaction-dialog');
      const amount = dialog.getByLabel('Amount (₹)');
      await expect(amount).toHaveValue('42.50');
      await amount.fill('dajm');
      await expect(amount).toHaveValue('42.50');
      await expect(dialog.getByRole('alert')).toHaveText('Use digits and at most two decimal places.');
      await amount.fill('42.51');
      await expect(dialog.getByRole('alert')).toHaveCount(0);
      await amount.fill('42.50');
      await expect(amount).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
      await expect(dialog.getByRole('radio', { name: 'Expense', exact: true })).toBeChecked();
      await expect(dialog.getByLabel('Description')).toHaveValue(description);
      await expect(dialog.getByLabel('Transaction date')).toHaveValue('2090-01-15');
      await expect(dialog.getByLabel('Note (optional)')).toHaveValue('Existing note');
      await expect(dialog.getByRole('combobox', { name: 'Account', exact: true })).toHaveValue(String(fixture.body.account_id));
      await expect(dialog.getByRole('combobox', { name: 'Category', exact: true })).toHaveValue(String(fixture.body.category_id));
      await expect(dialog.getByRole('button', { name: 'Manage categories', exact: true })).toHaveText('Edit');
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
      await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
      await expect(dialog).toHaveCSS('background-color', 'rgb(29, 25, 42)');
      await expect(amount).toHaveCSS('color', 'rgb(255, 255, 255)');
      await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
      await expect(dialog).toBeHidden();
    } finally { await discardEditEntry(request, fixture.id); }
  });
}

test('edit draft survives category editor and review, then confirms exact amount and revision', async ({ page, request }) => {
  const description = 'Edit review fixture';
  const fixture = await seedEditEntry(request, 'expense', description);
  try {
    await page.setViewportSize({ width: 320, height: 900 });
    const dialog = await openEdit(page, description);
    await dialog.getByLabel('Amount (₹)').fill('73.25');
    await dialog.getByLabel('Note (optional)').fill('Updated note');
    await dialog.getByRole('button', { name: 'Manage categories', exact: true }).click();
    await expect(page.getByRole('dialog', { name: 'Manage categories', exact: true })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog.getByLabel('Amount (₹)')).toHaveValue('73.25');
    const updates = [];
    page.on('request', (request) => { if (request.method() === 'PUT' && request.url().endsWith('/transactions/' + fixture.id)) updates.push(request.postDataJSON()); });
    await dialog.getByRole('button', { name: 'Review changes' }).click();
    await expect(dialog.getByRole('button', { name: 'Confirm update' })).toBeVisible();
    expect(updates).toHaveLength(0);
    expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
    await dialog.getByRole('button', { name: 'Back to edit' }).click();
    await expect(dialog.getByLabel('Amount (₹)')).toHaveValue('73.25');
    await expect(dialog.getByLabel('Description')).toHaveValue(description);
    await expect(dialog.getByLabel('Note (optional)')).toHaveValue('Updated note');
    await dialog.getByRole('button', { name: 'Review changes' }).click();
    await dialog.getByRole('button', { name: 'Confirm update' }).click();
    await expect(dialog).toBeHidden();
    expect(updates).toHaveLength(1);
    expect(updates[0]).toMatchObject({ amount: '73.25', revision: 1, kind: 'expense', account_id: fixture.body.account_id, category_id: fixture.body.category_id });
    expect(updates[0]).not.toHaveProperty('transaction-kind');
    const saved = await (await request.get('http://127.0.0.1:8018/api/transactions/' + fixture.id)).json();
    expect(saved.amount_minor).toBe('7325');
    expect(saved.revision).toBe(2);
  } finally { await discardEditEntry(request, fixture.id); }
});

test('transfer editor keeps the amount and both accounts in the shared layout', async ({ page, request }) => {
  const description = 'Edit transfer layout fixture';
  const fixture = await seedEditEntry(request, 'transfer', description);
  try {
    const dialog = await openEdit(page, description);
    await expect(dialog).toHaveClass('transaction-dialog');
    await expect(dialog.getByLabel('Amount (₹)')).toHaveValue('42.50');
    await expect(dialog.getByRole('radio', { name: 'Transfer', exact: true })).toBeChecked();
    await expect(dialog.getByLabel('From account')).toHaveValue(String(fixture.body.account_id));
    await expect(dialog.getByLabel('To account')).toHaveValue(String(fixture.body.destination_account_id));
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
  } finally { await discardEditEntry(request, fixture.id); }
});


test('new transaction rejects letters, negative amounts, exponents and extra decimals', async ({ page }) => {
  await page.goto('/#transactions/new');
  const dialog = page.getByRole('dialog', { name: 'New transaction', exact: true });
  const amount = dialog.getByLabel('Amount (₹)');
  await expect(amount).toBeVisible();
  await amount.pressSequentially('dajm');
  await expect(amount).toHaveValue('');
  await expect(dialog.getByRole('alert')).toHaveText('Use digits and at most two decimal places.');
  await amount.fill('1250.50');
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  for (const invalid of ['12abc', '-12', '1e3', '1,250.50', '1250.501', '12.3.4']) {
    await amount.fill(invalid);
    await expect(amount).toHaveValue('1250.50');
    await expect(dialog.getByRole('alert')).toBeVisible();
  }
  for (const valid of ['', '0', '0.', '0.2', '0.25', '123456.78']) {
    await amount.fill(valid);
    await expect(amount).toHaveValue(valid);
    await expect(dialog.getByRole('alert')).toHaveCount(0);
  }
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
});
