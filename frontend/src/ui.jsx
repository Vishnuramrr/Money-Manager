import { useEffect, useId, useRef, useState } from 'react';
import { AlertCircle, Inbox, Pencil, Plus, Trash2, X } from 'lucide-react';
import { dateLabel, money, today } from './format';

export const kinds = ['income', 'expense', 'transfer'];
export const titleCase = (word) => word[0].toUpperCase() + word.slice(1);
export const rupeePattern = '[0-9]+([.][0-9]{1,2})?';

export function useLoad(load, dependencies) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    const controller = new AbortController();
    setState({ loading: true });
    load(controller.signal).then(
      (data) => { if (!controller.signal.aborted) setState({ data }); },
      (error) => { if (!controller.signal.aborted) setState({ error: error.message }); },
    );
    return () => controller.abort();
  }, [...dependencies, attempt]);
  return { ...state, retry: () => setAttempt((value) => value + 1) };
}

export function useSave(onSuccess) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const busy = useRef(false);
  async function run(save, message) {
    if (busy.current) return;
    busy.current = true;
    setPending(true);
    setError('');
    try {
      await save();
      onSuccess(message);
    } catch (failure) {
      setError(failure.message);
    } finally {
      busy.current = false;
      setPending(false);
    }
  }
  return { pending, error, run };
}

export function PageTitle({ title, children }) {
  return <header className="page-title"><h1>{title}</h1>{children && <div className="page-actions">{children}</div>}</header>;
}

export function AddButton({ children, onClick }) {
  return <button className="button primary" onClick={onClick}><Plus size={17} />{children}</button>;
}

export function Field({ label, children }) {
  return <label className="field"><span>{label}</span>{children}</label>;
}

export function MonthPicker({ month, onChange }) {
  return <input type="month" className="month" aria-label="Reporting month" value={month} onChange={(event) => event.target.value && onChange(event.target.value)} required />;
}

export function ErrorMessage({ children }) {
  return children && <div className="error" role="alert"><AlertCircle size={17} /> <span>{children}</span></div>;
}

export function LoadState({ state }) {
  if (state.loading) return <div className="panel load" role="status"><span className="spinner" /> Loading your data…</div>;
  if (state.error) return <div className="panel"><ErrorMessage>{state.error}</ErrorMessage><button className="button secondary" onClick={state.retry}>Try again</button></div>;
  return null;
}

export function Empty({ title, children }) {
  return <div className="empty"><div className="empty-icon"><Inbox size={21} /></div><strong>{title}</strong>{children && <p>{children}</p>}</div>;
}

export function Dialog({ title, close, pending, children, className }) {
  const titleId = useId();
  const ref = useRef(null);
  useEffect(() => {
    const element = ref.current;
    const previous = document.activeElement;
    element.showModal();
    return () => { element.close(); if (previous?.isConnected) previous.focus(); };
  }, []);
  return <dialog ref={ref} className={className} aria-labelledby={titleId} onCancel={(event) => { event.preventDefault(); if (!pending) close(); }}>
    <div className="dialog-head"><h2 id={titleId}>{title}</h2><button className="icon-button" type="button" aria-label="Close dialog" onClick={close} disabled={pending}><X size={20} /></button></div>
    {children}
  </dialog>;
}

export function Confirm({ title, text, action, save, message, done, close }) {
  const request = useSave(done);
  return <Dialog title={title} close={close} pending={request.pending}>
    {text && <p className="muted">{text}</p>}<ErrorMessage>{request.error}</ErrorMessage>
    <div className="dialog-actions">
      <button className="button secondary" onClick={close} disabled={request.pending}>Cancel</button>
      <button className="button danger" disabled={request.pending} onClick={() => request.run(save, message)}>{request.pending ? 'Working…' : action}</button>
    </div>
  </Dialog>;
}

const categoryColors = {
  housing: ['#7939e8', '#c4b5fd'], groceries: ['#15803d', '#86efac'],
  shopping: ['#c2410c', '#fdba74'], healthcare: ['#1d4ed8', '#93c5fd'],
  utilities: ['#be185d', '#f9a8d4'], dining: ['#a16207', '#fde047'],
  transport: ['#0e7490', '#67e8f9'], education: ['#7e22ce', '#d8b4fe'],
  freelance: ['#047857', '#6ee7b7'], salary: ['#047857', '#6ee7b7'],
};
const categoryPalette = Object.values(categoryColors);
const shortMonth = new Intl.DateTimeFormat('en-IN', { month: 'short', timeZone: 'UTC' });

function categoryColor(name) {
  const key = name.trim().toLowerCase();
  if (categoryColors[key]) return categoryColors[key];
  const hash = Array.from(key).reduce((value, letter) => (value * 31 + letter.codePointAt(0)) % categoryPalette.length, 0);
  return categoryPalette[hash];
}

export function TransactionTable({ entries, edit, voidEntry }) {
  const localDate = today();
  if (!entries.length) return <Empty title="No transactions found">New transactions will appear here.</Empty>;
  return <div className="table-scroll history-table-wrap" role="region" aria-label="Transaction table" tabIndex={0}>
    <table className="history-table">
      <thead><tr><th scope="col">Date</th><th scope="col">Transaction</th><th scope="col">Category</th>
        <th scope="col">Account</th><th scope="col" className="right">Amount</th>{edit && <th scope="col" className="right">Actions</th>}</tr></thead>
      <tbody>{entries.map((row) => {
        const category = row.category_name ?? (row.kind === 'transfer' ? 'Account transfer' : 'Uncategorized');
        const [color, darkColor] = categoryColor(category);
        return <tr key={row.id} style={{ '--category-color': color, '--category-dark': darkColor }}>
          <td className="history-date-cell"><time className="history-date" dateTime={row.transaction_date} aria-label={dateLabel(row.transaction_date)}>
            <strong>{Number(row.transaction_date.slice(8, 10))}</strong>
            <span>{shortMonth.format(new Date(row.transaction_date + 'T00:00:00Z'))} <small>{row.transaction_date.slice(0, 4)}</small></span>
          </time></td>
          <td className="history-description"><strong>{row.description}</strong>
            <span className={'history-kind ' + row.kind}>{titleCase(row.kind)}</span>
            {row.voided_at ? <span className="badge neutral transaction-status">Deleted</span>
              : row.transaction_date > localDate && <span className="badge neutral transaction-status">Scheduled</span>}
          </td>
          <td className="history-category"><span className="history-category-label"><i aria-hidden="true" />{category}</span></td>
          <td className="history-account">{row.account_name}{row.destination_account_name && <small>To {row.destination_account_name}</small>}</td>
          <td className="right history-amount-cell"><span className={'history-amount value ' + (row.voided_at ? 'voided' : row.kind)}>
            {row.kind === 'income' ? '+' : row.kind === 'expense' ? '−' : ''}{money(row.amount_minor)}
          </span></td>
          {edit && <td className="history-actions">{!row.voided_at && <div className="row-actions">
            <button type="button" className="button history-edit" title="Edit transaction" aria-label={'Edit ' + row.description} onClick={() => edit(row)}><Pencil size={16} aria-hidden="true" /></button>
            <button type="button" className="button history-delete" title="Delete transaction" aria-label={'Delete ' + row.description} onClick={() => voidEntry(row)}><Trash2 size={16} aria-hidden="true" /></button>
          </div>}</td>}
        </tr>;
      })}</tbody>
    </table>
  </div>;
}
