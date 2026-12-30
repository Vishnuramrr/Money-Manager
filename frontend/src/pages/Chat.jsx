import { useEffect, useRef, useState } from 'react';
import { ArrowDownLeft, ArrowDownRight, ArrowRight, ArrowUpRight, BookOpen, ChartColumn, Database, Landmark, MessageCircle, Mic, ReceiptText, Send, Sparkles, Square, Target, UserRound, Volume2 } from 'lucide-react';
import { api } from '../api';
import { dateLabel, money, monthLabel } from '../format';
import { ErrorMessage, PageTitle } from '../ui';
import { useVoice } from './useVoice';
import './chat.css';

const questionLimit = 600;
const suggestions = [
  ['What is my income this month?', ArrowDownLeft],
  ['How much did I spend this month?', ArrowUpRight],
  ['What is my net savings?', Landmark],
  ['Which category has the highest expenses?', ChartColumn],
  ['Compare my expenses with last month.', ArrowDownRight],
  ['What are my biggest expenses?', ReceiptText],
  ['How can I save more money?', Target],
];

const errorText = {
  chat_busy: 'Local AI is answering another question. Try again in a moment.',
  embedding_busy: 'The local knowledge search is busy. Try again in a moment.',
  ollama_unavailable: 'The local model is unavailable. Start Ollama and try again.',
  generation_timeout: 'The local model took too long to answer. You can try again.',
  insufficient_memory: 'There is not enough free memory for the local model right now.',
  generation_failed: 'The local model could not complete this answer. Try again.',
};

function contextFor(turns, retryId) {
  const completed = turns.slice(0, retryId == null ? turns.length : turns.findIndex((turn) => turn.id === retryId))
    .filter((turn) => turn.response);
  const trimTurn = (content) => Array.from(content).slice(0, 500).join('');
  return completed.slice(-2).flatMap(({ question, response }) => {
    const { answer_kind, ledger_question, reporting_month } = response.metadata || {};
    const assistant = {
      role: 'assistant',
      content: answer_kind === 'ledger' ? 'A ledger report was shown.' : trimTurn(response.answer),
    };
    if (answer_kind === 'ledger' && ledger_question && reporting_month) {
      assistant.ledger_question = trimTurn(ledger_question);
      assistant.reporting_month = reporting_month;
    }
    return [{ role: 'user', content: trimTurn(question) }, assistant];
  });
}

function validDate(value) {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    Number.isFinite(Date.parse(value + 'T00:00:00Z'));
}

function displayValue(value) {
  if (value === null) return 'Not set';
  return typeof value === 'string' && /^-?\d+$/.test(value) ? money(value) : 'Unavailable';
}

function LedgerAnswer({ answer, metadata }) {
  const rows = Array.isArray(metadata.ledger_facts) ? metadata.ledger_facts.filter((fact) => typeof fact?.label === 'string') : [];
  const periods = Array.isArray(metadata.reporting_months) && metadata.reporting_months.length
    ? metadata.reporting_months : [metadata.reporting_month];
  const periodText = [...new Set(periods.filter(validDate).map((month) => monthLabel(month.slice(0, 7))))].join(' · ');
  // The API pairs each formatted figure line with its structured ledger fact.
  const figurePrefixes = rows.map(({ label, reporting_month, transaction_date }) => {
    const date = reporting_month || transaction_date;
    return (date ? date + ' · ' : '') + label + ': ';
  });
  const explanation = answer.split('\n').filter((line) => !figurePrefixes.some((prefix) => line.startsWith(prefix))).join('\n');
  return <>
    {periodText && <p className="chat-period">{periodText}</p>}
    {validDate(metadata.balance_as_of) && <p className="muted">Balance as of {dateLabel(metadata.balance_as_of)}</p>}
    {explanation && <p className="chat-text">{explanation}</p>}
    {rows.length > 0 && <dl className="chat-facts" aria-label="Ledger figures in INR">
      {rows.map(({ label, amount_minor, reporting_month, transaction_date }, index) =>
        <div className="chat-fact" key={index}>
          <dt>{label}{validDate(reporting_month) && <small>{monthLabel(reporting_month.slice(0, 7))}</small>}
            {validDate(transaction_date) && <small>{dateLabel(transaction_date)}</small>}</dt>
          <dd>{displayValue(amount_minor)}</dd>
        </div>,
      )}
    </dl>}
  </>;
}

function Sources({ sources }) {
  const documents = Array.isArray(sources) ? sources.filter((source) => typeof source?.id === 'string') : [];
  if (!documents.length) return null;
  return <section className="chat-sources" aria-label="Knowledge sources">
    <h3><BookOpen size={16} aria-hidden="true" /> Knowledge sources</h3>
    <ol>{documents.map((source, index) => {
      const title = [source.metadata?.title, source.metadata?.source, source.id]
        .find((value) => typeof value === 'string' && value.trim());
      const details = [source.metadata?.source, source.metadata?.section, source.id]
        .filter((detail, position, all) => typeof detail === 'string' && detail.trim() && detail !== title && all.indexOf(detail) === position);
      return <li key={source.id + ':' + index}>
        <strong>{title}</strong>
        {details.length > 0 && <small>{details.join(' · ')}</small>}
        {typeof source.quote === 'string' && source.quote.trim() && <blockquote>{source.quote}</blockquote>}
      </li>;
    })}</ol>
  </section>;
}

function Reply({ response, id, voice }) {
  const metadata = response.metadata || {};
  const ledger = metadata.answer_kind === 'ledger';
  const status = response.status;
  const numbersOnly = ledger && metadata.numbers_only === true;
  const isSpeaking = voice.speaking === id;
  let label = ledger ? 'Personal ledger · INR' : 'Knowledge answer';
  if (!ledger && metadata.memory_limited) label = 'Knowledge answer · low-memory mode';
  if (status === 'insufficient_context') label = 'Insufficient context';
  else if (status === 'clarification_required') label = 'Clarification needed';
  return <div className="chat-reply">
    {!numbersOnly && <span className={'chat-answer-type' + (ledger ? ' chat-ledger-type' : '')}>
      {ledger ? <Database size={14} aria-hidden="true" /> : <BookOpen size={14} aria-hidden="true" />}
      {label}
    </span>}
    {ledger && !numbersOnly ? <LedgerAnswer answer={response.answer} metadata={metadata} />
      : <p className="chat-text">{response.answer}</p>}
    {!ledger && <Sources sources={response.sources} />}
    <div className="chat-reply-voice">
      <button type="button" className="button secondary chat-speak"
        onClick={() => isSpeaking ? voice.stopSpeaking() : voice.speak(id, response.answer)}>
        {isSpeaking ? <Square size={14} aria-hidden="true" /> : <Volume2 size={15} aria-hidden="true" />}
        {isSpeaking ? 'Stop Speaking' : 'Speak'}
      </button>
      {isSpeaking && <span className="muted" role="status">{voice.playbackStatus}</span>}
      {voice.playbackError?.id === id && <ErrorMessage>{voice.playbackError.message}</ErrorMessage>}
    </div>
  </div>;
}

export function Chat() {
  const [turns, setTurns] = useState([]);
  const [draft, setDraft] = useState('');
  const [voiceDraft, setVoiceDraft] = useState(false);
  const [activeId, setActiveId] = useState(null);
  const activeRequest = useRef(null);
  const nextId = useRef(0);
  const workspace = useRef(null);
  const thread = useRef(null);
  const nearEnd = useRef(true);
  const pending = activeId !== null;
  const questionInput = useRef(null);
  const [speechVoice, setSpeechVoice] = useState(() => {
    try { return localStorage.getItem('smart-finance-speech-voice') === 'male' ? 'male' : 'female'; }
    catch { return 'female'; }
  });
  const selectedVoice = useRef(speechVoice);
  const voice = useVoice((text) => {
    const combined = [questionInput.current?.value.trim(), text].filter(Boolean).join(' ');
    if (combined.length > questionLimit) {
      throw new Error('The draft and transcript exceed 600 characters. Shorten your draft or recording.');
    }
    setDraft(combined);
    setVoiceDraft(true);
    questionInput.current?.focus();
  }, selectedVoice);
  const capturing = voice.phase === 'recording' || voice.phase === 'requesting';

  function changeVoice(event) {
    const value = event.target.value;
    selectedVoice.current = value;
    setSpeechVoice(value);
    try { localStorage.setItem('smart-finance-speech-voice', value); }
    catch { /* The selection still works when storage is unavailable. */ }
  }

  function cancelVoiceInput() {
    voice.cancelCapture();
  }

  useEffect(() => () => activeRequest.current?.abort(), []);
  useEffect(() => {
    if (thread.current && nearEnd.current) thread.current.scrollTop = thread.current.scrollHeight;
  }, [turns, activeId]);

  async function send(text, { retryId, clearDraft = false, speakReply = false } = {}) {
    const question = text.trim();
    if (!question || question.length > questionLimit || activeRequest.current) return;
    cancelVoiceInput();
    const controller = new AbortController();
    activeRequest.current = controller;
    const id = retryId ?? ++nextId.current;
    const body = { question, conversation_context: contextFor(turns, retryId) };
    nearEnd.current = true;
    if (clearDraft) {
      setDraft('');
      setVoiceDraft(false);
    }
    setActiveId(id);
    const turn = { id, question, speakReply };
    setTurns((previous) => retryId == null ? [...previous, turn]
      : previous.map((existing) => existing.id === id ? turn : existing));

    try {
      const response = await api('/ai/chat', { method: 'POST', body, signal: controller.signal });
      if (typeof response?.answer !== 'string' || !response.answer.trim()) {
        throw new Error('The assistant returned an empty response. You can try again.');
      }
      if (!controller.signal.aborted) {
        setTurns((previous) => previous.map((turn) => turn.id === id ? { ...turn, response } : turn));
        if (speakReply) void voice.speak(id, response.answer);
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        const message = errorText[error.code] || (error instanceof SyntaxError
          ? 'The assistant returned an unreadable response. You can try again.' : error.message);
        setTurns((previous) => previous.map((turn) => turn.id === id ? { ...turn, error: message } : turn));
      }
    } finally {
      if (activeRequest.current === controller) {
        activeRequest.current = null;
        if (!controller.signal.aborted) setActiveId(null);
      }
    }
  }

  return <>
    <PageTitle title="AI chat" />
    <div className="chat-layout">
      <section className="panel chat-workspace" aria-labelledby="chat-thread-title" ref={workspace}>
        <header className="chat-header">
          <span className="chat-avatar" aria-hidden="true"><MessageCircle size={19} /></span>
          <div className="chat-identity"><h2 id="chat-thread-title">Finance assistant</h2><p className="muted">Local chat · Read-only ledger access</p></div>
          <label className="chat-voice-select">
            Voice
            <select value={speechVoice} onChange={changeVoice}>
              <option value="male">Male</option>
              <option value="female">Female</option>
            </select>
          </label>
        </header>

        <div className="chat-thread" ref={thread} role="log" aria-label="Conversation" tabIndex={0}
          onScroll={(event) => {
            const list = event.currentTarget;
            nearEnd.current = list.scrollHeight - list.scrollTop - list.clientHeight < 48;
          }}>
          {!turns.length && <div className="chat-empty">
            <span className="chat-empty-icon" aria-hidden="true"><Sparkles size={24} /></span>
            <h3>What would you like to know?</h3>
            <p>Choose a suggested question or ask your own.</p>
          </div>}
          {turns.map((turn) => <div className="chat-turn" key={turn.id}>
            <div className="chat-message chat-user">
              <div className="chat-speaker"><UserRound size={14} aria-hidden="true" /> You</div>
              <p className="chat-text">{turn.question}</p>
            </div>
            {turn.response && <Reply response={turn.response} id={turn.id} voice={voice} />}
            {turn.error && <div className="chat-reply">
              <ErrorMessage>{turn.error}</ErrorMessage>
              {turn.id === turns.at(-1)?.id &&
                <button className="button secondary" type="button" disabled={pending}
                  onClick={() => send(turn.question, { retryId: turn.id, speakReply: turn.speakReply })}>Try again</button>}
            </div>}
          </div>)}
        </div>

        <form className="chat-composer" onKeyDown={(event) => {
          if (event.key === 'Escape' && voice.phase !== 'idle') {
            event.preventDefault();
            cancelVoiceInput();
          }
        }} onSubmit={(event) => {
          event.preventDefault();
          send(draft, { clearDraft: true, speakReply: voiceDraft });
        }}>
          <label htmlFor="chat-question">Your question</label>
          <div className="chat-input-row">
            <textarea id="chat-question" ref={questionInput} value={draft} onChange={(event) => {
              const text = event.target.value;
              setDraft(text);
              if (!text.trim()) setVoiceDraft(false);
            }}
              rows={2} maxLength={questionLimit} required placeholder="Ask a financial question…"
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  if (!pending && draft.trim()) event.currentTarget.form.requestSubmit();
                }
              }} />
            <button type="button" className="button secondary chat-mic"
              title={capturing ? 'Stop recording' : 'Start recording'}
              aria-label={capturing ? 'Stop recording' : 'Start recording'}
              aria-pressed={capturing} aria-describedby="chat-mic-help"
              disabled={pending || voice.phase === 'processing'}
              onClick={() => {
                if (capturing) voice.stopCapture();
                else voice.startCapture();
              }}>
              {capturing ? <Square size={19} aria-hidden="true" /> : <Mic size={19} aria-hidden="true" />}
            </button>
            <button className="button primary" disabled={pending || !draft.trim()} type="submit">
              <Send size={16} aria-hidden="true" /> Send
            </button>
          </div>
          <div className="chat-voice-row">
            <small id="chat-mic-help" className="muted">Tap the microphone to speak. Tap again to stop.</small>
            {voice.phase !== 'idle' && <button type="button" className="button secondary chat-cancel-voice"
              onClick={cancelVoiceInput}>Cancel voice input</button>}
          </div>
          <p className="chat-status muted" role="status">
            {pending ? <><span className="spinner" aria-hidden="true" /> Getting an answer…</>
              : voice.phase === 'requesting' ? 'Waiting for microphone permission…'
              : voice.phase === 'recording' ? 'Recording…'
              : voice.phase === 'processing' ? <><span className="spinner" aria-hidden="true" /> Processing recording…</>
              : voice.notice}
          </p>
          {voice.error && <ErrorMessage>{voice.error}</ErrorMessage>}
        </form>
      </section>

      <aside className="panel chat-prompts" aria-labelledby="chat-prompts-title">
        <h2 id="chat-prompts-title">Suggested questions</h2>
        <ul>{suggestions.map(([question, Icon]) => <li key={question}>
          <button className="chat-prompt" type="button" disabled={pending} onClick={() => {
            send(question);
            if (window.matchMedia('(max-width: 1100px)').matches) {
              workspace.current?.scrollIntoView({ block: 'start' });
              thread.current?.focus({ preventScroll: true });
            }
          }}>
            <span className="chat-prompt-icon" aria-hidden="true"><Icon size={16} /></span>
            <span>{question}</span><ArrowRight size={15} aria-hidden="true" />
          </button>
        </li>)}</ul>
      </aside>
    </div>
  </>;
}
