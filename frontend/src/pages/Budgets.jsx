import { useState } from 'react';
import { api } from '../api';
import { amountInput, money, monthParam, positive } from '../format';
import { AddButton, Dialog, ErrorMessage, Field, LoadState, rupeePattern, useLoad, useSave } from '../ui';

function BudgetForm({ budget, month, categories, done, close }) {
  const request = useSave(done);
  function submit(event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const body = budget ? { limit: values.limit } : { month: month + '-01', limit: values.limit, category_id: values.category_id ? Number(values.category_id) : null };
    request.run(() => api(budget ? '/budgets/' + budget.id : '/budgets', { method: budget ? 'PATCH' : 'POST', body }), budget ? 'Budget updated.' : 'Budget created.');
  }
  return <Dialog title={budget ? 'Edit budget limit' : 'New monthly budget'} close={close} pending={request.pending} className="budget-dialog">
    <p className="budget-form-intro">{budget ? 'Update the limit for this budget' : 'Set a monthly spending limit'}</p>
    <form className="budget-form" onSubmit={submit}><div className="form-grid">
      {budget ? <div className="budget-scope-summary"><span>Budget scope</span><strong>{budget.category_name || 'Overall budget'}</strong></div> :
        <Field label="Budget scope"><select name="category_id"><option value="">Overall spending</option>{categories.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>}
      <Field label="Budget month"><input type="month" value={month} readOnly /></Field>
      <Field label="Monthly limit (₹)"><input name="limit" inputMode="decimal" pattern={rupeePattern} title="Enter an amount with up to two decimal places" maxLength={24} placeholder="0.00" defaultValue={budget ? amountInput(budget.limit_minor) : ''} required /></Field>
    </div><ErrorMessage>{request.error}</ErrorMessage>
    <div className="dialog-actions"><button type="button" className="button secondary" disabled={request.pending} onClick={close}>Cancel</button><button className="button primary" disabled={request.pending}>{request.pending ? 'Saving…' : 'Save budget'}</button></div></form>
  </Dialog>;
}

function BudgetAction({ dialog, month, done, close }) {
  const state = useLoad(async (signal) => {
    if (dialog.type === 'create') return { categories: await api('/categories/expense', { signal }) };
    if (dialog.budget.category_id !== null) return { budget: dialog.budget };
    // The overall status has amounts but no resource ID for editing.
    const rows = await api('/budgets', { query: monthParam(month), signal });
    const budget = rows.find((row) => row.category_id === null);
    if (!budget) throw new Error('This overall budget is no longer available.');
    return { budget };
  }, [dialog, month]);

  if (!state.data) return <Dialog title={dialog.title} close={close} className="budget-dialog"><LoadState state={state} /></Dialog>;
  const { budget, categories } = state.data;
  return <BudgetForm budget={budget} month={month} categories={categories} close={close} done={done} />;
}

function BudgetSummary({ budget, edit, create }) {
  const overall = budget.category_id === null;
  const hasLimit = budget.limit_minor != null;
  const spent = BigInt(budget.spent_minor);
  const limit = hasLimit ? BigInt(budget.limit_minor) : 0n;
  const over = positive(budget.overage_minor);
  const near = limit > 0n && spent * 100n >= limit * 80n;
  const percent = limit > 0n ? (spent * 100n + limit / 2n) / limit : null;
  const basisPoints = limit > 0n ? spent * 10000n / limit : spent > 0n && hasLimit ? 10000n : 0n;
  const progress = Number(basisPoints > 10000n ? 10000n : basisPoints) / 100;
  const status = over ? 'Limit exceeded' : near ? '80% of limit reached' : hasLimit ? 'Within budget' : 'Not set';
  return <section className={'panel budget-summary budget-overview-card' + (over ? ' budget-over' : near ? ' budget-near' : '')}>
    <header className="budget-overview-heading"><h3>{budget.category_name || 'Overall budget'}</h3><span className="budget-state">{status}</span></header>
    {overall && <div className="budget-usage-ring" role="img" aria-label={percent == null ? status : percent.toString() + '% of limit used'}>
      <svg viewBox="0 0 120 120" aria-hidden="true"><circle className="budget-ring-track" cx="60" cy="60" r="50" /><circle className="budget-ring-progress" cx="60" cy="60" r="50" pathLength="100" strokeDasharray={progress + ' 100'} transform="rotate(-90 60 60)" /></svg>
      <div><strong>{percent == null ? '—' : percent.toString() + '%'}</strong><span>of limit used</span></div>
    </div>}
    <dl className="budget-overview-values">
      <div><dt>Limit</dt><dd>{hasLimit ? money(budget.limit_minor) : 'Not set'}</dd></div>
      <div><dt>Spent</dt><dd>{money(budget.spent_minor)}</dd></div>
      {hasLimit && <div className={over ? 'destructive' : ''}><dt>{over ? 'Over budget' : 'Remaining'}</dt><dd>{money(over ? budget.overage_minor : budget.remaining_minor)}</dd></div>}
    </dl>
    <div className="budget-overview-actions">
      {hasLimit && <button className="button secondary" onClick={edit}>Edit limit</button>}
      {overall && <AddButton onClick={create}>New budget</AddButton>}
    </div>
  </section>;
}

export function Budgets({ version, changed, month }) {
  const [dialog, setDialog] = useState(null);
  const state = useLoad(signal => api('/dashboard/budget-status', { query: monthParam(month), signal }), [month, version]);
  const close = () => setDialog(null);
  const done = message => { close(); changed(message); };
  const create = () => setDialog({ type: 'create', title: 'New monthly budget' });
  const edit = budget => setDialog({ type: 'edit', title: 'Edit budget limit', budget });
  const data = state.data;
  return <section className="accounts-budget-column" aria-labelledby="budgets-title">
    <h2 id="budgets-title" className="visually-hidden">Budgets</h2>
    {!data ? <LoadState state={state} /> : <>
      <BudgetSummary budget={{ ...data.overall_budget, category_id: null }} edit={() => edit({ ...data.overall_budget, category_id: null })} create={create} />
      {data.category_budgets.map(budget => <BudgetSummary key={budget.id} budget={budget} edit={() => edit(budget)} create={create} />)}
    </>}
    {dialog && <BudgetAction dialog={dialog} month={month} done={done} close={close} />}
  </section>;
}
