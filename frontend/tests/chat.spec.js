import { expect, test } from '@playwright/test';

const endpoint = '**/api/ai/chat';
const cors = { 'Access-Control-Allow-Origin': 'http://127.0.0.1:5173' };
const incomePrompt = 'What is my income this month?';
const advicePrompt = 'How can I save more money?';
const knowledge = {
  status: 'ok',
  answer: 'Review recurring subscriptions each month.',
  metadata: { answer_kind: 'knowledge' },
  sources: [{
    id: 'saving-guide',
    quote: 'Review recurring subscriptions each month.',
    similarity: 0.83,
    metadata: { title: 'Small savings habits', source: 'Budget guide', section: 'Recurring costs' },
  }],
};
const exactLedger = {
  status: 'ok',
  answer: 'Ledger comparison for January 2090 and December 2089.\n2090-01-01 · Income: INR 90,071,992,547,409.93\n2089-12-01 · Income: INR 0.01\nIncome change: INR 90,071,992,547,409.92',
  sources: [],
  metadata: {
    answer_kind: 'ledger',
    currency: 'INR',
    reporting_month: '2090-01-01',
    reporting_months: ['2090-01-01', '2089-12-01'],
    ledger_facts: [
      { label: 'Income', amount_minor: '9007199254740993', reporting_month: '2090-01-01' },
      { label: 'Income', amount_minor: '1', reporting_month: '2089-12-01' },
      { label: 'Income change', amount_minor: '9007199254740992' },
    ],
  },
};

function routeChat(page, handle) {
  return page.route(endpoint, (route) => route.request().method() === 'POST' ? handle(route) : route.continue());
}

function reply(route, json, status = 200) {
  return route.fulfill({ json, status, headers: cors });
}

async function typeQuestion(page, question) {
  const input = page.getByRole('textbox', { name: 'Your question' });
  await input.fill(question);
  await input.press('Enter');
}

test('real local ledger endpoint accepts a typed question and follow-up from dashboard navigation', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Financial overview' })).toBeVisible();
  const navigation = page.getByRole('navigation', { name: 'Main navigation' });
  await expect(navigation.getByRole('link', { name: 'AI Chat', exact: true })).toHaveCount(0);
  await page.getByRole('link', { name: 'Open AI Chat', exact: true }).click();
  await expect(page.getByRole('link', { name: 'Open AI Chat', exact: true })).toHaveAttribute('aria-current', 'page');
  await expect(page.getByRole('button', { name: 'Send', exact: true })).toBeDisabled();

  const first = page.waitForResponse((response) => response.url().endsWith('/api/ai/chat') && response.request().method() === 'POST');
  await typeQuestion(page, 'What is my total income in January 2090?');
  expect((await first).status()).toBe(200);
  const conversation = page.getByRole('log', { name: 'Conversation' });
  await expect(conversation.getByText('Personal ledger · INR')).toBeVisible();
  await expect(conversation.getByText('January 2090', { exact: true })).toBeVisible();
  await expect(conversation.getByText('₹0.00', { exact: true })).toBeVisible();
  await expect(conversation.getByRole('region', { name: 'Knowledge sources' })).toHaveCount(0);

  const followUp = page.waitForResponse((response) => response.url().endsWith('/api/ai/chat') && response.request().method() === 'POST');
  await typeQuestion(page, 'And last month?');
  const result = await followUp;
  expect(result.status()).toBe(200);
  const body = result.request().postDataJSON();
  expect(body.conversation_context.map((turn) => turn.role)).toEqual(['user', 'assistant']);
  expect(body.conversation_context[0].content).toBe('What is my total income in January 2090?');
  expect(body.conversation_context[1]).toEqual({
    role: 'assistant', content: 'A ledger report was shown.',
    reporting_month: '2090-01-01', ledger_question: body.conversation_context[0].content,
  });
  expect((await result.json()).metadata.reporting_month).toBe('2089-12-01');
  await expect(conversation.getByText('December 2089', { exact: true })).toBeVisible();
  await expect(conversation.getByText('Personal ledger · INR')).toHaveCount(2);

  await navigation.getByRole('link', { name: 'Dashboard', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Category' })).toBeVisible();
});

test('desktop suggestions submit directly and show loading, reporting months, and exact INR amounts', async ({ page }, testInfo) => {
  let release;
  const responseReady = new Promise((resolve) => { release = resolve; });
  const requests = [];
  await routeChat(page, async (route) => {
    requests.push(route.request().postDataJSON());
    await responseReady;
    await reply(route, exactLedger);
  });
  await page.goto('/#chat');
  await expect(page.getByRole('heading', { name: 'What would you like to know?' })).toBeVisible();
  await page.getByRole('button', { name: incomePrompt, exact: true }).click();
  await expect(page.getByRole('log').getByText(incomePrompt, { exact: true })).toBeVisible();
  await expect(page.getByRole('status').getByText('Getting an answer…')).toBeVisible();
  await expect(page.getByRole('button', { name: advicePrompt, exact: true })).toBeDisabled();
  expect(requests).toEqual([{ question: incomePrompt, conversation_context: [] }]);

  release();
  await expect(page.getByRole('log').getByText('January 2090 · December 2089', { exact: true })).toBeVisible();
  await expect(page.getByText('₹9,00,71,99,25,47,409.93', { exact: true })).toBeVisible();
  await expect(page.getByText('₹0.01', { exact: true })).toBeVisible();
  await expect(page.getByText('₹9,00,71,99,25,47,409.92', { exact: true })).toBeVisible();
  await expect(page.getByRole('status').getByText('Getting an answer…')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('chat-desktop.png'), fullPage: true });
});

test('renders local API errors, retries, empty responses, and insufficient context', async ({ page }) => {
  let attempt = 0;
  const requestBodies = [];
  await routeChat(page, (route) => {
    requestBodies.push(route.request().postDataJSON());
    attempt += 1;
    if (attempt === 1) return reply(route, { error: { code: 'ollama_unavailable', message: 'Offline' } }, 503);
    if (attempt === 2) return route.fulfill({ status: 204, headers: cors });
    return reply(route, { status: 'insufficient_context', answer: 'No relevant local sources were found.', sources: [], metadata: { answer_kind: 'knowledge' } });
  });
  await page.goto('/#chat');
  await typeQuestion(page, advicePrompt);
  await expect(page.getByRole('alert')).toContainText('Start Ollama and try again.');
  await page.getByRole('button', { name: 'Try again', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('empty response');
  await page.getByRole('button', { name: 'Try again', exact: true }).click();
  const log = page.getByRole('log', { name: 'Conversation' });
  await expect(log.getByText('Insufficient context', { exact: true })).toBeVisible();
  await expect(log.getByText('No relevant local sources were found.')).toBeVisible();
  await expect(log.getByText(advicePrompt, { exact: true })).toHaveCount(1);
  await expect(log.getByRole('region', { name: 'Knowledge sources' })).toHaveCount(0);
  expect(requestBodies).toEqual(Array(3).fill({ question: advicePrompt, conversation_context: [] }));
});

for (const width of [768, 390, 320]) {
  test(width + 'px chat shows knowledge sources and keeps the composer and suggestions accessible', async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 844 });
    await routeChat(page, (route) => reply(route, knowledge));
    await page.goto('/#chat');
    await expect(page.getByRole('link', { name: 'Open AI Chat', exact: true })).toHaveAttribute('aria-current', 'page');
    const prompts = page.getByRole('complementary', { name: 'Suggested questions' });
    await expect(prompts.getByRole('button')).toHaveCount(7);
    const selected = prompts.getByRole('button', { name: advicePrompt, exact: true });
    await selected.click();
    await expect(page.getByRole('log').getByText('Knowledge answer', { exact: true })).toBeVisible();
    const sources = page.getByRole('region', { name: 'Knowledge sources' });
    await expect(sources.getByText('Small savings habits', { exact: true })).toBeVisible();
    await expect(sources.getByText('Budget guide · Recurring costs · saving-guide', { exact: true })).toBeVisible();
    await expect(sources.getByText(knowledge.sources[0].quote, { exact: true })).toBeVisible();
    await expect(page.getByRole('textbox', { name: 'Your question' })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (width === 390) {
      await expect(page.getByRole('log')).toBeFocused();
      await page.evaluate(() => scrollTo(0, 0));
      await expect(page.getByRole('heading', { name: 'AI chat' })).toBeInViewport();
      await page.screenshot({ path: testInfo.outputPath('chat-mobile.png'), fullPage: true });
    }
  });
}

test('low-memory knowledge mode shows real citations without a model error banner', async ({ page }) => {
 await routeChat(page, route => reply(route, { ...knowledge, metadata: { answer_kind: 'knowledge', generation_method: 'retrieval', memory_limited: true } }));
 await page.goto('/#chat');
 await typeQuestion(page, advicePrompt);
 const conversation = page.getByRole('log', { name: 'Conversation' });
 await expect(conversation.getByText('Knowledge answer · low-memory mode', { exact: true })).toBeVisible();
 await expect(conversation.getByText(knowledge.answer, { exact: true }).first()).toBeVisible();
 await expect(conversation.getByRole('region', { name: 'Knowledge sources' })).toBeVisible();
 await expect(page.getByRole('alert')).toHaveCount(0);
});
