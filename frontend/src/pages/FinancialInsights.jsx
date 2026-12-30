import { SpendingTrend } from './SpendingTrend';
import { useState } from 'react';
import { Download } from 'lucide-react';
import { api } from '../api';
import { currentMonth, dateLabel, money, monthLabel, monthParam } from '../format';
import { ErrorMessage, LoadState, useLoad } from '../ui';

function TrendHeading({ period, setPeriod }) {
  return <header className="section-heading trend-heading">
    <h2 id="spending-trend-title">Monthly overview</h2>
    <select className="trend-period" aria-label="Spending trend period" value={period} onChange={(event) => setPeriod(Number(event.target.value))}>
      <option value={1}>1 month</option><option value={3}>3 months</option><option value={6}>6 months</option><option value={12}>1 year</option>
    </select>
  </header>;
}

export function FinancialInsights({ month, version, reviewOnly = false }) {
  const [period, setPeriod] = useState(1);
  const state = useLoad((signal) => api('/insights', { query: { ...monthParam(month), months: period }, signal }), [month, version, period]);
  if (!state.data) return <section className="panel insights-panel">{!reviewOnly && <TrendHeading period={period} setPeriod={setPeriod} />}<LoadState state={state} /></section>;
  const data = state.data;
  if (reviewOnly) return <section className="panel expense-review">
    <details><summary>Expense checks · {monthLabel(month)} · {data.expense_flags.length} to review</summary>
      <p className="muted">Suggestions for review, not confirmed errors. Checks cover this month, independently of search filters. Scheduled and deleted expenses are excluded.</p>
      {data.review_truncated && <p className="destructive">Partial review: limited to 5,000 recent expenses and 50 flags. Monthly totals remain complete.</p>}
      {data.expense_flags.length ? <ul className="expense-flags">{data.expense_flags.map((flag) => <li key={flag.kind + flag.ids.join('-')}>
        <div><strong>{flag.kind === 'possible_duplicate' ? 'Possible duplicate' : 'Unusually large expense'} · {flag.description}</strong>
          <p>{dateLabel(flag.date)} · {money(flag.amount_minor)} · Transaction {flag.ids.join(', ')}</p>
          <small>{flag.reason}</small></div>
      </li>)}</ul> : <p>No issues flagged. Unusual amounts need at least five earlier expenses in the same category; this is not a full fraud check.</p>}
    </details>
  </section>;
  return <section className="panel insights-panel" aria-labelledby="spending-trend-title">
    <TrendHeading period={period} setPeriod={setPeriod} />
    <SpendingTrend series={data.series} />
  </section>;
}

export function LedgerBackup() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function download() {
    if (busy) return;
    setBusy(true); setError('');
    try {
      const blob = await api('/data/backup', { responseType: 'blob' });
      const url = URL.createObjectURL(blob);
      try {
        const link = document.createElement('a');
        link.href = url; link.download = 'smart-finance-ledger-' + new Date().toISOString().replaceAll(':', '-') + '.zip';
        document.body.appendChild(link); link.click(); link.remove();
      } finally { setTimeout(() => URL.revokeObjectURL(url), 1000); }
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <section className="panel ledger-backup"><details><summary>Backup &amp; restore</summary>
    <p>Download a verified snapshot of your financial ledger with a SHA-256 manifest. Save it in D:\Smart-Finance-AI\backups. This contains private financial data; keep it secure.</p>
    <button className="button secondary" disabled={busy} onClick={download}><Download size={16} aria-hidden="true" />{busy ? 'Preparing backup…' : 'Download ledger backup'}</button>
    <ErrorMessage>{error}</ErrorMessage>
    <p className="muted">The download includes accounts, transactions, categories, budgets and audit history. AI knowledge, voice models and configuration need the separate backup described in docs/backup-restore.md.</p>
    <h3>Restore safely</h3><p>Stop the backend first. In PowerShell at D:\Smart-Finance-AI, verify the saved ZIP before restoring:</p>
    <pre className="restore-command">{'.\\.venv\\Scripts\\python.exe -B scripts/restore-ledger.py "D:/Smart-Finance-AI/backups/YOUR-BACKUP.zip" --verify-only'}</pre>
    <p>Then repeat with <code>--confirm RESTORE</code> instead of <code>--verify-only</code>. This replaces the entire ledger and retains a verified pre-restore backup. Restart the backend and refresh the app afterwards.</p>
  </details></section>;
}
