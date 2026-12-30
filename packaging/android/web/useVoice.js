import { useEffect, useRef, useState } from 'react';

// Android build only: recognizer is explicitly on-device; no browser or cloud fallback.
export function useVoice(onTranscript, selectedVoice) {
 const transcript = useRef(onTranscript);
 transcript.current = onTranscript;
 const activeCapture = useRef(false);
 const activeSpeech = useRef(null);
 const [phase, setPhase] = useState('idle');
 const [speaking, setSpeaking] = useState(null);
 const [playbackStatus, setPlaybackStatus] = useState('');
 const [playbackError, setPlaybackError] = useState(null);
 const [notice, setNotice] = useState('');
 const [error, setError] = useState('');
 const bridge = window.SmartFinanceNative;
 useEffect(() => {
  function receive({ detail }) {
   if (['recording', 'processing', 'transcript', 'capture-error'].includes(detail.type) && !activeCapture.current) return;
   if (detail.type === 'recording') setPhase('recording');
   if (detail.type === 'processing') setPhase('processing');
   if (detail.type === 'transcript') {
    activeCapture.current = false; setPhase('idle');
    transcript.current(detail.text); setNotice('Transcript ready to edit and send.');
   }
   if (detail.type === 'capture-error') { activeCapture.current = false; setPhase('idle'); setError(detail.text); }
   if (detail.type === 'cancelled') { activeCapture.current = false; setPhase('idle'); }
   if (activeSpeech.current && String(detail.id) === activeSpeech.current.nativeId) {
    if (detail.type === 'speaking') setPlaybackStatus('Speaking…');
    if (['spoken', 'playback-error'].includes(detail.type)) {
     if (detail.type === 'playback-error') setPlaybackError({ id: activeSpeech.current.id, message: detail.text });
     activeSpeech.current = null; setSpeaking(null); setPlaybackStatus('');
    }
   }
  }
  window.addEventListener('smartfinance-voice', receive);
  return () => { window.removeEventListener('smartfinance-voice', receive); bridge.cancelCapture(); bridge.stopSpeaking(); };
 }, [bridge]);
 function cancelCapture() {
  activeCapture.current = false; bridge.cancelCapture(); setPhase('idle'); setNotice('Voice input cancelled.');
 }
 function stopSpeaking() { activeSpeech.current = null; bridge.stopSpeaking(); setSpeaking(null); setPlaybackStatus(''); }
 function startCapture() {
  stopSpeaking(); setError(''); setNotice(''); activeCapture.current = true; setPhase('requesting'); bridge.startCapture();
 }
 function stopCapture() { if (activeCapture.current) { setPhase('processing'); bridge.stopCapture(); } }
 async function speak(id, text) {
  cancelCapture(); stopSpeaking(); setPlaybackError(null); setNotice('');
  activeSpeech.current = { id, nativeId: String(id) }; setSpeaking(id); setPlaybackStatus('Preparing offline audio…');
  bridge.speak(String(id), text, selectedVoice.current);
 }
 return { phase, speaking, playbackStatus, playbackError, notice, error, startCapture, stopCapture, cancelCapture, speak, stopSpeaking };
}
