import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import captureModule from './voiceCapture.worklet.js?url&no-inline';

const SAMPLE_RATE = 16000;
const MAX_SECONDS = 30;

function stopTracks(stream) {
  stream?.getTracks().forEach((track) => track.stop());
}

function releaseCapture(session) {
  clearTimeout(session.timer);
  stopTracks(session.stream);
  session.stream = null;
  if (session.node) {
    session.node.port.onmessage = null;
    session.node.onprocessorerror = null;
    session.node.port.close();
    session.node.disconnect();
  }
  session.source?.disconnect();
  if (session.context?.state !== 'closed') session.context?.close().catch(() => {});
  session.node = session.source = session.context = null;
}

function releaseAudio(session) {
  if (session.audio) {
    session.audio.onended = session.audio.onerror = null;
    session.audio.pause();
    session.audio.removeAttribute('src');
    session.audio.load();
  }
  if (session.url) URL.revokeObjectURL(session.url);
  session.audio = session.url = null;
}

function releasePlayback(session) {
  session.controller.abort();
  releaseAudio(session);
}

function* speechSegments(text) {
  // The local SAPI endpoint accepts at most 2,000 Unicode characters per request.
  const characters = Array.from(text.trim());
  let start = 0;
  while (start < characters.length) {
    let end = Math.min(start + 2000, characters.length);
    if (end < characters.length) {
      let boundary = end;
      while (boundary > start && !/\s/u.test(characters[boundary])) boundary--;
      if (boundary > start) end = boundary;
    }
    const segment = characters.slice(start, end).join('').trim();
    if (segment) yield segment;
    start = end;
  }
}

async function encodeWav({ buffer, frames, rate }) {
  const count = Math.min(SAMPLE_RATE * MAX_SECONDS, Math.floor(frames * SAMPLE_RATE / rate));
  if (!count) throw new Error('No audio was captured. Tap the microphone and speak before stopping.');
  const context = new OfflineAudioContext(1, count, SAMPLE_RATE);
  const input = context.createBuffer(1, frames, rate);
  input.copyToChannel(new Float32Array(buffer, 0, frames), 0);
  const source = context.createBufferSource();
  source.buffer = input;
  source.connect(context.destination);
  source.start();
  const mono = (await context.startRendering()).getChannelData(0);

  const wav = new DataView(new ArrayBuffer(44 + count * 2));
  const tag = (offset, text) => Array.from(text, (character, index) => wav.setUint8(offset + index, character.charCodeAt(0)));
  tag(0, 'RIFF');
  wav.setUint32(4, wav.byteLength - 8, true);
  tag(8, 'WAVE');
  tag(12, 'fmt ');
  wav.setUint32(16, 16, true);
  wav.setUint16(20, 1, true);
  wav.setUint16(22, 1, true);
  wav.setUint32(24, SAMPLE_RATE, true);
  wav.setUint32(28, SAMPLE_RATE * 2, true);
  wav.setUint16(32, 2, true);
  wav.setUint16(34, 16, true);
  tag(36, 'data');
  wav.setUint32(40, count * 2, true);
  mono.forEach((value, index) => {
    const sample = Math.max(-1, Math.min(1, value));
    wav.setInt16(44 + index * 2, sample * (sample < 0 ? 32768 : 32767), true);
  });
  return new Blob([wav], { type: 'audio/wav' });
}

export function useVoice(onTranscript, selectedVoice) {
  const capture = useRef(null);
  const playback = useRef(null);
  const [phase, setPhase] = useState('idle');
  const [speaking, setSpeaking] = useState(null);
  const [playbackStatus, setPlaybackStatus] = useState('');
  const [playbackError, setPlaybackError] = useState(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  useEffect(() => () => {
    if (capture.current) {
      const session = capture.current;
      capture.current = null;
      session.controller.abort();
      releaseCapture(session);
    }
    if (playback.current) {
      const session = playback.current;
      playback.current = null;
      releasePlayback(session);
    }
  }, []);

  function cancelCapture() {
    const session = capture.current;
    if (!session) return;
    capture.current = null;
    session.controller.abort();
    releaseCapture(session);
    setPhase('idle');
    setNotice(session.phase === 'requesting'
      ? 'Voice input cancelled. Tap the microphone again after granting permission.' : 'Voice input cancelled.');
  }

  function stopSpeaking() {
    const session = playback.current;
    if (!session) return;
    playback.current = null;
    releasePlayback(session);
    setSpeaking(null);
    setPlaybackStatus('');
  }

  function failCapture(session, message) {
    if (capture.current !== session) return;
    capture.current = null;
    session.controller.abort();
    releaseCapture(session);
    setPhase('idle');
    setError(message);
  }

  async function transcribe(session, samples) {
    if (capture.current !== session) return;
    session.phase = 'processing';
    setPhase('processing');
    releaseCapture(session);
    try {
      const wav = await encodeWav(samples);
      if (capture.current !== session) return;
      const result = await api('/voice/transcribe', {
        method: 'POST', rawBody: wav, signal: session.controller.signal,
      });
      if (capture.current !== session) return;
      if (!result?.text?.trim()) throw new Error('No transcript was returned. Please try again.');
      onTranscript(result.text.trim());
      capture.current = null;
      setPhase('idle');
      setNotice('Transcript ready to edit and send.');
    } catch (failure) {
      failCapture(session, failure.message);
    }
  }

  async function startCapture() {
    if (capture.current) return;
    stopSpeaking();
    setError('');
    setNotice('');
    if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode || !window.OfflineAudioContext || !window.AudioContext) {
      setError('Microphone recording is unavailable here. Open Smart Finance on localhost in a supported browser.');
      return;
    }
    const session = { controller: new AbortController(), phase: 'requesting' };
    capture.current = session;
    setPhase('requesting');

    try {
      const context = session.context = new AudioContext();
      const permission = navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } }).then((stream) => {
        if (capture.current === session) session.stream = stream;
        else stopTracks(stream);
      });
      await Promise.all([permission, context.resume(), context.audioWorklet.addModule(captureModule)]);
      if (capture.current !== session) return;
      session.source = context.createMediaStreamSource(session.stream);
      session.node = new AudioWorkletNode(context, 'voice-capture', {
        outputChannelCount: [1], processorOptions: { seconds: MAX_SECONDS },
      });
      session.node.port.onmessage = ({ data }) => transcribe(session, data);
      session.node.onprocessorerror = () => failCapture(session, 'The browser could not capture microphone audio.');
      session.source.connect(session.node);
      // The worklet's output is silent. Connecting it keeps capture running.
      session.node.connect(context.destination);
      session.phase = 'recording';
      setPhase('recording');
      session.timer = setTimeout(stopCapture, MAX_SECONDS * 1000);
    } catch (failure) {
      const denied = ['NotAllowedError', 'SecurityError'].includes(failure.name);
      failCapture(session, denied ? 'Microphone permission was denied.' : 'The microphone could not be started. Check your audio input.');
    }
  }

  function stopCapture() {
    const session = capture.current;
    if (!session) return;
    if (session.phase === 'requesting') {
      cancelCapture();
      return;
    }
    if (session.phase !== 'recording') return;
    session.phase = 'processing';
    setPhase('processing');
    clearTimeout(session.timer);
    stopTracks(session.stream);
    session.stream = null;
    session.node.port.postMessage('finish');
    session.timer = setTimeout(() => failCapture(session, 'The browser did not finish the recording. Try again.'), 2000);
  }

  async function speak(id, text) {
    const voice = selectedVoice.current;
    cancelCapture();
    stopSpeaking();
    setError('');
    setNotice('');
    const session = { controller: new AbortController() };
    playback.current = session;
    setSpeaking(id);
    setPlaybackError(null);
    const segments = speechSegments(text);
    async function playNext() {
      if (playback.current !== session) return;
      const segment = segments.next();
      if (segment.done) {
        stopSpeaking();
        return;
      }
      setPlaybackStatus('Preparing audio…');
      try {
        const body = await api('/voice/speak', {
          method: 'POST', body: { text: segment.value, voice }, responseType: 'blob', signal: session.controller.signal,
        });
        if (playback.current !== session) return;
        session.url = URL.createObjectURL(body);
        const audio = session.audio = new Audio(session.url);
        audio.onended = () => {
          if (session.audio !== audio) return;
          releaseAudio(session);
          playNext();
        };
        audio.onerror = () => {
          if (session.audio !== audio) return;
          stopSpeaking();
          setPlaybackError({ id, message: 'The browser could not play the reply.' });
        };
        await audio.play();
        if (session.audio === audio) setPlaybackStatus('Speaking…');
      } catch (failure) {
        if (playback.current !== session) return;
        stopSpeaking();
        setPlaybackError({ id, message: failure.name === 'NotAllowedError' ? 'The browser blocked audio playback.' : failure.message });
      }
    }
    await playNext();
  }

  return { phase, speaking, playbackStatus, playbackError, notice, error, startCapture, stopCapture, cancelCapture, speak, stopSpeaking };
}
