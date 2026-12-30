import { useState } from 'react';
import { api } from '../api';
import { amountInput, dateLabel, money, monthParam, today } from '../format';
import { AddButton, Dialog, Empty, ErrorMessage, Field, LoadState, MonthPicker, PageTitle, rupeePattern, titleCase, useLoad, useSave } from '../ui';

import { Budgets } from './Budgets';

const accountKinds = ['bank', 'cash', 'other'];

function AccountForm({ account, done, close }) {
  const request = useSave(done);
  function submit(event) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    request.run(() => api(account ? '/accounts/' + account.id : '/accounts', { method: account ? 'PATCH' : 'POST', body }), account ? 'Account updated.' : 'Account created.');
  }
  return <Dialog title={account ? 'Edit account' : 'New account'} close={close} pending={request.pending} className="account-dialog">
    <p className="account-form-intro">{account ? 'Update the details for this account' : 'Add an account to track your money'}</p>
    <form className="account-form" onSubmit={submit}><div className="form-grid">
      <Field label="Account name"><input name="name" defaultValue={account?.name} required maxLength={200} autoFocus /></Field>
      <Field label="Account type"><select name="kind" defaultValue={account?.kind ?? 'cash'}>{accountKinds.map((kind) => <option key={kind} value={kind}>{titleCase(kind)}</option>)}</select></Field>
      <Field label="Opening date"><input name="opening_date" type="date" defaultValue={account?.opening_date ?? today()} required /></Field>
      <Field label="Opening balance (₹)"><input name="opening_balance" inputMode="decimal" pattern={'-?' + rupeePattern} title="Enter an amount with up to two decimal places" defaultValue={account ? amountInput(account.opening_balance_minor) : '0.00'} maxLength={24} required /></Field>
    </div>
    <ErrorMessage>{request.error}</ErrorMessage>
    <div className="dialog-actions"><button type="button" className="button secondary" onClick={close} disabled={request.pending}>Cancel</button><button className="button primary" disabled={request.pending}>{request.pending ? 'Saving…' : 'Save account'}</button></div></form>
  </Dialog>;
}

function AccountRow({ account, balance, edit }) {
  const negative = balance != null && BigInt(balance) < 0n;
  return <li className={'account-summary account-ledger-row account-ledger-' + account.kind}>
    <span className="account-letter" aria-hidden="true">{account.kind === 'bank' ? 'B' : account.kind === 'cash' ? 'C' : 'A'}</span>
    <div className="account-ledger-name"><h3>{account.name}</h3><p>{titleCase(account.kind)} account</p></div>
    <strong className={'account-ledger-value' + (negative ? ' destructive' : '')}>{money(balance)}</strong>
    <button className="button secondary" aria-label="Edit account" onClick={() => edit(account)}>Edit</button>
  </li>;
}

export function Accounts({ version, changed, accountTab, month, setMonth }) {
  const [dialog, setDialog] = useState(null);
  const state = useLoad(async (signal) => {
    const [accounts, balances] = await Promise.all([
      api('/accounts', { signal }),
      api('/dashboard/balances', { query: monthParam(month), signal }),
    ]);
    return { accounts, balances: new Map(balances.account_balances.map(row => [row.id, row.balance_minor])), total: balances.total_balance_minor, asOf: balances.balance_as_of };
  }, [version, month]);
  const accounts = state.data ? accountKinds.flatMap(kind => state.data.accounts.filter(account => account.kind === kind)) : [];
  const close = () => setDialog(null);
  const done = message => { close(); changed(message); };
  return <div className="accounts-overview">
    <PageTitle title="Accounts">
      <MonthPicker month={month} onChange={setMonth} />
      <AddButton onClick={() => setDialog({ type: 'create' })}>New account</AddButton>
    </PageTitle>
    {state.data && <p className="accounts-as-of">Balances as of {dateLabel(state.data.asOf)}</p>}
    <div className={'accounts-overview-grid' + (accountTab === 'list' ? ' accounts-only' : '')}>
      <section id="account-list" className="panel account-ledger-panel" aria-labelledby="account-list-title">
        <h2 id="account-list-title" className="visually-hidden">Account list</h2>
        {!state.data ? <LoadState state={state} /> : <>
          <div className="account-ledger-total"><span>Total balance</span><strong>{money(state.data.total)}</strong></div>
          {accounts.length ? <ul className="account-ledger-list">{accounts.map(account => <AccountRow key={account.id} account={account} balance={state.data.balances.get(account.id)} edit={account => setDialog({ type: 'edit', account })} />)}</ul>
            : <Empty title="No active accounts">Create an account to start tracking transactions.</Empty>}
        </>}
      </section>
      {accountTab !== 'list' && <Budgets version={version} changed={changed} month={month} />}
    </div>
    {dialog && <AccountForm account={dialog.account} done={done} close={close} />}
  </div>;
}
