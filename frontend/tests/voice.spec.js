import { expect, test } from '@playwright/test';

const cors = { 'Access-Control-Allow-Origin': 'http://127.0.0.1:5173' };
const question = 'How much did I spend in January?';
const answer = 'Review the transaction history for the selected month.';
const chatReply = { status: 'ok', answer, metadata: { answer_kind: 'knowledge' }, sources: [] };
const mic = (page) => page.getByRole('button', { name: /^(Start|Stop) recording$/ });
const draft = (page) => page.getByRole('textbox', { name: 'Your question' });

function post(page, endpoint, handle) {
  return page.route('**/api' + endpoint, (route) =>
    route.request().method() === 'POST' ? handle(route) : route.continue());
}

async function syntheticMicrophone(page, mode = 'granted', wav = null) {
  await page.addInitScript(({ permission, wav }) => {
    const testStreams = new WeakMap();
    const createSource = AudioContext.prototype.createMediaStreamSource;
    AudioContext.prototype.createMediaStreamSource = function (stream) {
      if (!testStreams.has(stream)) return createSource.call(this, stream);
      const clip = testStreams.get(stream);
      if (!clip) {
        const tone = this.createOscillator();
        tone.start();
        return tone;
      }
      const input = this.createBufferSource();
      input.buffer = clip;
      input.onended = () => { window.voiceTest.sampleFinished = true; };
      input.start(this.currentTime + 0.3);
      return input;
    };
    window.voiceTest = { stopped: 0 };
    navigator.mediaDevices.getUserMedia = async () => {
      if (permission === 'denied') throw new DOMException('Permission denied', 'NotAllowedError');
      const source = new AudioContext();
      const stream = source.createMediaStreamDestination();
      const clip = wav ? await source.decodeAudioData(Uint8Array.from(atob(wav), (byte) => byte.charCodeAt(0)).buffer) : null;
      testStreams.set(stream.stream, clip);
      const [track] = stream.stream.getAudioTracks();
      const stop = track.stop.bind(track);
      track.stop = () => {
        stop();
        window.voiceTest.stopped++;
        window.voiceTest.trackState = track.readyState;
        source.close();
      };
      if (permission === 'delayed') {
        await new Promise((resolve) => { window.voiceTest.grant = resolve; });
      }
      return stream.stream;
    };
  }, { permission: mode, wav });
}

async function openChat(page) {
  await page.goto('/#chat');
  await expect(mic(page)).toBeVisible();
}

test('tap starts and a second tap stops WAV recording and the edited transcript gets a spoken reply', async ({ page }) => {
  await syntheticMicrophone(page);
  await observePlayback(page);
  const spokenTexts = [];
  const spokenVoices = [];
  page.on('request', (request) => {
    if (request.url().endsWith('/api/voice/speak') && request.method() === 'POST') {
      spokenTexts.push(request.postDataJSON().text);
      spokenVoices.push(request.postDataJSON().voice);
    }
  });
  let chatBody;
  let uploaded;
  let finishUpload;
  const gate = new Promise((resolve) => { finishUpload = resolve; });
  await post(page, '/voice/transcribe', async (route) => {
    uploaded = route.request().postDataBuffer();
    expect(route.request().headers()['content-type']).toBe('audio/wav');
    await gate;
    await route.fulfill({ json: { text: 'How much did I spend?' }, headers: cors });
  });
  await post(page, '/ai/chat', async (route) => {
    chatBody = route.request().postDataJSON();
    await route.fulfill({ json: chatReply, headers: cors });
  });
  await openChat(page);
  const voice = page.getByRole('combobox', { name: 'Voice', exact: true });
  await expect(voice.getByRole('option')).toHaveText(['Male', 'Female']);
  await voice.selectOption({ label: 'Female' });
  try {
    await mic(page).click();
    await expect(page.getByText('Recording…', { exact: true })).toBeVisible();
    // Let the synthetic stream supply multiple Web Audio render quanta.
    await page.waitForTimeout(1200);
    expect(uploaded).toBeUndefined();
    await expect(mic(page)).toHaveAttribute('aria-pressed', 'true');
    await mic(page).click();
    await expect(page.getByText('Processing recording…')).toBeVisible();
    await expect.poll(() => Boolean(uploaded)).toBe(true);
    expect(uploaded.toString('ascii', 0, 4)).toBe('RIFF');
    expect(uploaded.toString('ascii', 8, 12)).toBe('WAVE');
    expect(uploaded.readUInt32LE(4) + 8).toBe(uploaded.length);
    expect(uploaded.readUInt16LE(20)).toBe(1);
    expect(uploaded.readUInt16LE(22)).toBe(1);
    expect(uploaded.readUInt32LE(24)).toBe(16000);
    expect(uploaded.readUInt16LE(34)).toBe(16);
    expect(uploaded.readUInt32LE(40)).toBe(uploaded.length - 44);
    expect(uploaded.subarray(44).some((byte) => byte !== 0)).toBe(true);
    expect(await page.evaluate(() => window.voiceTest)).toEqual({ stopped: 1, trackState: 'ended' });
    expect(chatBody).toBeUndefined();
    expect(spokenTexts).toEqual([]);
  } finally {
    finishUpload();
  }
  await expect(draft(page)).toHaveValue('How much did I spend?');
  await draft(page).fill(question);
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.getByText(answer)).toBeVisible();
  expect(chatBody).toEqual({ question, conversation_context: [] });
  const stop = page.getByRole('log').getByRole('button', { name: 'Stop Speaking' });
  await expect(page.getByText('Speaking…', { exact: true })).toBeVisible();
  expect(spokenTexts).toEqual([answer]);

  expect(spokenVoices).toEqual(['female']);
  await voice.selectOption({ label: 'Male' });

  // A typed follow-up stays silent even when the previous reply is speaking.
  await draft(page).fill('What about last month?');
  await draft(page).press('Enter');
  await expect(page.getByText(answer, { exact: true })).toHaveCount(2);
  expect(spokenTexts).toEqual([answer]);

  // Explicit playback replaces the current audio. Both URLs must be released.
  await page.getByRole('button', { name: 'Speak', exact: true }).last().click();
  await expect.poll(() => spokenTexts.length).toBe(2);
  expect(spokenVoices).toEqual(['female', 'male']);
  await expect.poll(() => page.evaluate(() => window.playbackTest.created.length)).toBe(2);
  await expect(stop).toHaveCount(1);
  expect(await page.evaluate(() => {
    const { audios, revoked, created } = window.playbackTest;
    return audios[0].paused && !audios[0].hasAttribute('src') && revoked[0] === created[0];
  })).toBe(true);
  await stop.click();
  await expect(stop).toHaveCount(0);
  expect(await page.evaluate(() => window.playbackTest.created.every(
    (url, index) => url === window.playbackTest.revoked[index],
  ))).toBe(true);
});

test('a local English WAV is transcribed by live Whisper into the editable composer', async ({ page, request }) => {
  const phrase = 'Please check my monthly budget.';
  const speech = await request.post('http://127.0.0.1:8018/api/voice/speak', { data: { text: phrase } });
  expect(speech.status()).toBe(200);
  await syntheticMicrophone(page, 'granted', (await speech.body()).toString('base64'));
  await openChat(page);
  await mic(page).focus();
  await page.keyboard.press('Space');
  await expect(page.getByText('Recording…', { exact: true })).toBeVisible();
  await page.waitForFunction(() => window.voiceTest.sampleFinished);
  const response = page.waitForResponse((result) => result.url().endsWith('/api/voice/transcribe') && result.request().method() === 'POST',
    { timeout: 20000 });
  await page.keyboard.press('Space');
  const transcription = await response;
  expect(transcription.status(), await transcription.text()).toBe(200);
  await expect(draft(page)).toHaveValue(/monthly budget/i);
  expect(await page.evaluate(() => window.voiceTest.trackState)).toBe('ended');
});

test('permission denial shows an error and leaves typed chat usable', async ({ page }) => {
  await syntheticMicrophone(page, 'denied');
  await post(page, '/ai/chat', (route) => route.fulfill({ json: chatReply, headers: cors }));
  await openChat(page);
  await mic(page).focus();
  await page.keyboard.press('Space');
  await expect(page.getByRole('alert')).toContainText('Microphone permission was denied.');
  await draft(page).fill(question);
  await draft(page).press('Enter');
  await expect(page.getByText(answer)).toBeVisible();
});

test('Escape cancels a recording, releases its track and preserves the draft', async ({ page }) => {
  await syntheticMicrophone(page);
  let uploads = 0;
  await post(page, '/voice/transcribe', (route) => {
    uploads++;
    return route.fulfill({ json: { text: 'Unexpected recording' }, headers: cors });
  });
  await openChat(page);
  await draft(page).fill('An existing draft');
  await mic(page).focus();
  await page.keyboard.press('Space');
  await expect(page.getByText('Recording…', { exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByText('Voice input cancelled.')).toBeVisible();
  await expect(draft(page)).toHaveValue('An existing draft');
  expect(await page.evaluate(() => window.voiceTest.trackState)).toBe('ended');
  expect(uploads).toBe(0);
});

test('stopping while permission is pending cleans up a late microphone stream', async ({ page }) => {
  await syntheticMicrophone(page, 'delayed');
  await openChat(page);
  await mic(page).focus();
  await page.keyboard.press('Space');
  await expect(page.getByText('Waiting for microphone permission…')).toBeVisible();
  await page.keyboard.press('Space');
  await expect(page.getByText('Voice input cancelled.')).toBeVisible();
  await page.waitForFunction(() => window.voiceTest.grant);
  await page.evaluate(() => window.voiceTest.grant());
  await expect.poll(() => page.evaluate(() => window.voiceTest.trackState)).toBe('ended');
  await expect(draft(page)).toHaveValue('');
});

test('transcription errors preserve the draft and return the microphone to idle', async ({ page }) => {
  await syntheticMicrophone(page);
  await post(page, '/voice/transcribe', (route) => route.fulfill({
    status: 429, json: { error: { message: 'Local Whisper is already transcribing a recording.' } }, headers: cors,
  }));
  await openChat(page);
  await draft(page).fill('An existing draft');
  await mic(page).focus();
  await page.keyboard.press('Space');
  await expect(page.getByText('Recording…', { exact: true })).toBeVisible();
  await page.waitForTimeout(1200);
  await page.keyboard.press('Space');
  await expect(page.getByRole('alert')).toContainText('Local Whisper is already transcribing');
  await expect(draft(page)).toHaveValue('An existing draft');
  await expect(mic(page)).toBeEnabled();
});

async function observePlayback(page) {
  await page.addInitScript(() => {
    window.playbackTest = { revoked: [], created: [], audios: [] };
    const AudioElement = window.Audio;
    window.Audio = function (url) {
      const audio = new AudioElement(url);
      window.playbackTest.audio = audio;
      window.playbackTest.audios.push(audio);
      return audio;
    };
    const create = URL.createObjectURL.bind(URL);
    URL.createObjectURL = (blob) => {
      const url = create(blob);
      window.playbackTest.created.push(url);
      return url;
    };
    const revoke = URL.revokeObjectURL.bind(URL);
    URL.revokeObjectURL = (url) => {
      window.playbackTest.revoked.push(url);
      revoke(url);
    };
  });
}

test('live SAPI audio plays and Stop Speaking releases the WAV at mobile width', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await observePlayback(page);
  await post(page, '/ai/chat', (route) => route.fulfill({ json: chatReply, headers: cors }));
  await openChat(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await draft(page).fill(question);
  await draft(page).press('Enter');
  await expect(page.getByText(answer, { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Speak', exact: true })).toBeVisible();
  expect(await page.evaluate(() => window.playbackTest.created)).toEqual([]);
  const response = page.waitForResponse((result) => result.url().endsWith('/api/voice/speak') && result.request().method() === 'POST');
  await page.getByRole('button', { name: 'Speak', exact: true }).click();
  const spoken = await response;
  expect(spoken.status()).toBe(200);
  expect(spoken.headers()['content-type']).toBe('audio/wav');
  expect((await spoken.body()).toString('ascii', 0, 4)).toBe('RIFF');
  await expect(page.getByText('Speaking…', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Stop Speaking' }).click();
  await expect(page.getByRole('button', { name: 'Speak', exact: true })).toBeVisible();
  expect(await page.evaluate(() => {
    const { audio, created, revoked } = window.playbackTest;
    return audio.paused && !audio.hasAttribute('src') && created.length === 1 && created[0] === revoked[0];
  })).toBe(true);
});

test('long replies use bounded SAPI requests and revoke audio after natural completion', async ({ page, request }) => {
  const sample = await request.post('http://127.0.0.1:8018/api/voice/speak', { data: { text: answer } });
  expect(sample.status()).toBe(200);
  const wav = await sample.body();
  const reply = 'Budget planning. '.repeat(130) + 'Review spending each month.';
  const segments = [];
  await post(page, '/ai/chat', (route) => route.fulfill({ json: { ...chatReply, answer: reply }, headers: cors }));
  await post(page, '/voice/speak', (route) => {
    segments.push(route.request().postDataJSON().text);
    return route.fulfill({ body: wav, contentType: 'audio/wav', headers: cors });
  });
  await observePlayback(page);
  await openChat(page);
  await draft(page).fill(question);
  await draft(page).press('Enter');
  await page.getByRole('button', { name: 'Speak', exact: true }).click();
  await expect.poll(() => segments.length, { timeout: 10000 }).toBe(2);
  await expect(page.getByRole('button', { name: 'Speak', exact: true })).toBeVisible({ timeout: 10000 });
  expect(segments.join(' ')).toBe(reply);
  expect(segments.every((segment) => Array.from(segment).length <= 2000)).toBe(true);
  expect(await page.evaluate(() => {
    const { audio, created, revoked } = window.playbackTest;
    return audio.paused && !audio.hasAttribute('src') && created.length === 2 &&
      created.every((url, index) => url === revoked[index]);
  })).toBe(true);
});
