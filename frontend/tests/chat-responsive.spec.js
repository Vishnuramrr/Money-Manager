import { expect, test } from '@playwright/test';
const knowledge = {
 status: 'ok', answer: 'Review your recorded expenses and budget. '.repeat(65),
 metadata: { answer_kind: 'knowledge', generation_method: 'retrieval', memory_limited: true },
 sources: [{ id: 'local-guide', similarity: .85, quote: 'A'.repeat(350), metadata: { title: 'Verified source ' + 'Title'.repeat(35), source: 'Local guide', section: 'Example' } }],
};
for (const [width, height] of [[320, 568], [375, 667], [390, 844], [430, 932], [768, 1024], [1024, 768], [1280, 900], [667, 375], [390, 400]]) {
 test(`chat messages composer and citations fit ${width}x${height}`, async ({ page }, info) => {
  await page.setViewportSize({ width, height });
  let spoken = 0;
  const requests = [];
  page.on('request', request => { if (request.url().includes('/api/voice/speak') && request.method() === 'POST') spoken++; });
  await page.route('**/api/ai/chat', route => { requests.push(route.request().postDataJSON()); return route.fulfill({ json: knowledge }); });
  await page.goto('/#chat');
  const input = page.getByRole('textbox', { name: 'Your question' });
  const mic = page.getByRole('button', { name: 'Start recording', exact: true });
  const send = page.getByRole('button', { name: 'Send', exact: true });
  await input.fill('How can I review my expenses?');
  const [inputBox, micBox, sendBox, composerBox] = await Promise.all([input.boundingBox(), mic.boundingBox(), send.boundingBox(), page.locator('.chat-input-row').boundingBox()]);
  for (const bounds of [inputBox, micBox, sendBox]) {
   expect(bounds.x).toBeGreaterThanOrEqual(composerBox.x - 1);
   expect(bounds.x + bounds.width).toBeLessThanOrEqual(composerBox.x + composerBox.width + 1);
  }
  expect(micBox.height).toBeGreaterThanOrEqual(44);
  expect(sendBox.height).toBeGreaterThanOrEqual(44);
  if (width <= 600) {
   expect(inputBox.width).toBeCloseTo(composerBox.width, 0);
   expect(micBox.y).toBeGreaterThanOrEqual(inputBox.y + inputBox.height);
   expect(Math.abs(micBox.y - sendBox.y)).toBeLessThan(1);
  }
  if (width <= 850) await expect(input).toHaveCSS('font-size', '16px');
  if (width <= 1100) {
   const [workspace, prompts] = await Promise.all([page.locator('.chat-workspace').boundingBox(), page.locator('.chat-prompts').boundingBox()]);
   expect(prompts.y).toBeGreaterThan(workspace.y);
  }
  await send.click();
  const log = page.getByRole('log', { name: 'Conversation' });
  await expect(log.getByText('Knowledge answer · low-memory mode', { exact: true })).toBeVisible();
  await expect(log.getByRole('region', { name: 'Knowledge sources' })).toBeVisible();
  await expect.poll(() => log.evaluate(node => node.scrollHeight - node.scrollTop - node.clientHeight < 48)).toBe(true);
  expect(await log.evaluate(node => node.scrollHeight > node.clientHeight)).toBe(true);
  expect(await page.locator('.chat-workspace').evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(requests[0]).toEqual({ question: 'How can I review my expenses?', conversation_context: [] });
  expect(spoken).toBe(0);
  await page.getByRole('combobox', { name: 'Voice' }).selectOption('male');
  await expect(page.getByRole('combobox', { name: 'Voice' })).toHaveValue('male');
  await page.screenshot({ path: info.outputPath('chat-responsive.png'), fullPage: true });
 });
}
