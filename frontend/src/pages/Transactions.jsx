import { useEffect, useId, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Download, GripHorizontal, Pencil, Plus, RotateCcw, Search, SlidersHorizontal, X } from 'lucide-react';
import { api } from '../api';
import { amountInput, dateLabel, monthBounds, today } from '../format';
import { AddButton, Confirm, Dialog, ErrorMessage, Field, kinds, LoadState, PageTitle, rupeePattern, titleCase, TransactionTable, useLoad, useSave } from '../ui';

const emptyFilters = { search: '', kind: '', account_id: '', category_id: '', start: '', end: '' };
const categoryOrderKey = 'smart-finance-category-order';
const transactionsViewKey = 'smart-finance-transactions-view';

function readTransactionsView(transactionMonth) {
  let saved;
  try {
    saved = JSON.parse(localStorage.getItem(transactionsViewKey));
  } catch {
    // Start with the defaults if saved preferences are unavailable.
  }
  const filters = { ...emptyFilters };
  for (const key of Object.keys(filters)) {
    if (typeof saved?.filters?.[key] === 'string') filters[key] = saved.filters[key];
  }
  const bounds = monthBounds(transactionMonth);
  if (bounds && transactionMonth !== saved?.month) Object.assign(filters, bounds);
  const searchText = filters.search.slice(0, 200);
  return { filters: { ...filters, search: searchText.trim() }, searchText, month: bounds ? transactionMonth : saved?.month };
}

function readCategoryOrder() {
  try {
    const stored = JSON.parse(localStorage.getItem(categoryOrderKey));
    return {
      income: Array.isArray(stored?.income) ? stored.income : [],
      expense: Array.isArray(stored?.expense) ? stored.expense : [],
    };
  } catch {
    return { income: [], expense: [] };
  }
}
const option = (item) => <option key={item.id} value={item.id}>{item.name}</option>;

function csvText(value) {
  const text = String(value ?? '');
  // Keep user-entered text from being interpreted as a spreadsheet formula.
  const safe = /^[\t\r\n]|^\s*[=+\-@]/.test(text) ? "'" + text : text;
  return '"' + safe.replaceAll('"', '""') + '"';
}

async function downloadTransactions(query, signal) {
  const lines = ['Date,Description,Type,Category,Account,Destination account,Amount (INR),Note'];
  let cursor = null;
  do {
    const page = await api('/transactions', { query: { ...query, limit: 200, cursor }, signal });
    for (const row of page.items) {
      const amount = (row.kind === 'expense' ? '-' : '') + amountInput(row.amount_minor);
      lines.push([
        row.transaction_date, csvText(row.description), row.kind, csvText(row.category_name),
        csvText(row.account_name), csvText(row.destination_account_name), amount, csvText(row.note),
      ].join(','));
    }
    cursor = page.next_cursor;
  } while (cursor);
  if (signal.aborted) return;

  const url = URL.createObjectURL(new Blob(['\uFEFF', lines.join('\r\n'), '\r\n'], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'transactions-' + today() + '.csv';
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function entryOptions(items, selected, label) {
  if (!selected || items.some((item) => item.id === selected)) return items;
  return [...items, { id: selected, name: label || 'Existing selection' }];
}

function CategoryPencil({ onClick, disabled, children }) {
  return <button type="button" className="button secondary category-pencil" title="Manage categories"
    aria-label="Manage categories" aria-haspopup="dialog" disabled={disabled} onClick={onClick}>
    {children || <Pencil size={16} aria-hidden="true" />}
  </button>;
}

function CategoryDialog({ initialKind, income, expense, onChange, onReorder, close }) {
  const [kind, setKind] = useState(initialKind);
  const [action, setAction] = useState(null);
  const [message, setMessage] = useState('');
  const [name, setName] = useState('');
  const drag = useRef(null);
  const [dropTarget, setDropTarget] = useState(null);
  const categories = (kind === 'income' ? income : expense).filter((item) => !item.archived_at);
  const request = useSave((notice) => {
    setMessage(notice);
    setAction(null);
  });

  function reorder(from, to) {
    if (from === to || to < 0 || to >= categories.length) return;
    const ids = categories.map((item) => item.id);
    const [id] = ids.splice(from, 1);
    ids.splice(to, 0, id);
    const saved = onReorder(kind, ids);
    setMessage(categories[from].name + ' moved to position ' + (to + 1) + ' of ' + ids.length + '.'
      + (saved ? '' : ' Browser storage is unavailable. This order may reset on reload.'));
  }

  function rowAtPointer(event) {
    const row = document.elementFromPoint(event.clientX, event.clientY)?.closest('[data-category-index]');
    return row?.parentElement === event.currentTarget.closest('.category-list')
      ? Number(row.dataset.categoryIndex) : null;
  }

  function finishDrag(event, drop = false) {
    if (drag.current?.pointerId !== event.pointerId) return;
    const { from } = drag.current;
    drag.current = null;
    setDropTarget(null);
    const target = drop ? rowAtPointer(event) : null;
    if (target !== null) reorder(from, target);
  }

  function begin(type, category) {
    setMessage('');
    setName(category?.name ?? '');
    setAction({ type, category });
  }

  function save(path, options, notice) {
    request.run(async () => onChange(await api(path, options), action.type), notice);
  }

  function submit(event) {
    event.preventDefault();
    const body = { name: name.trim() };
    if (action.type === 'edit') {
      save('/categories/' + action.category.id, { method: 'PATCH', body }, 'Category renamed.');
    } else {
      save('/categories', { method: 'POST', body: { ...body, kind } }, 'Category added.');
    }
  }

  return <Dialog title="Manage categories" close={close} pending={request.pending}>
    <div className="category-toolbar">
      <Field label="Category type"><select value={kind} disabled={request.pending} onChange={(event) => {
        setKind(event.target.value);
        setAction(null);
        setMessage('');
      }}><option value="expense">Expense</option><option value="income">Income</option></select></Field>
      <button type="button" className="button primary category-action" aria-label="Add category" title="Add category"
        disabled={request.pending} onClick={() => begin('add')}><Plus size={19} aria-hidden="true" /></button>
    </div>

    {action && <div className="category-editor">
      <form onSubmit={submit}>
        <Field label="Category name"><input key={action.category?.id ?? 'new'} value={name} onChange={(event) => setName(event.target.value)}
          maxLength={200} required autoFocus disabled={request.pending} /></Field>
        <div className="card-actions">
          <button type="button" className="button secondary" disabled={request.pending} onClick={() => setAction(null)}>Cancel</button>
          <button className="button primary" disabled={request.pending || !name.trim()}>
            {action.type === 'edit' ? 'Save name' : 'Create category'}
          </button>
        </div>
      </form>
      <ErrorMessage>{request.error}</ErrorMessage>
    </div>}
    {message && <p className="category-feedback" role="status">{message}</p>}
    {categories.length ? <ul className="category-list" aria-label={titleCase(kind) + ' categories'}>
      {categories.map((category, index) => <li key={category.id} data-category-index={index}
        className={dropTarget === index ? 'category-drop-target' : undefined}>
        <span className="category-name">{category.name}</span>
        <button type="button" className="icon-button category-action" title="Edit category" aria-label={'Edit ' + category.name}
          disabled={request.pending} onClick={() => begin('edit', category)}><Pencil size={17} aria-hidden="true" /></button>
        <button type="button" className="icon-button category-action category-grip" aria-label={'Reorder ' + category.name}
          aria-keyshortcuts="ArrowUp ArrowDown" title="Drag to reorder or use the up and down arrow keys"
          disabled={request.pending || categories.length < 2}
          onKeyDown={(event) => {
            if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
            event.preventDefault();
            reorder(index, index + (event.key === 'ArrowUp' ? -1 : 1));
          }}
          onPointerDown={(event) => {
            if (!event.isPrimary || event.button !== 0) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            drag.current = { pointerId: event.pointerId, from: index };
            setDropTarget(index);
          }}
          onPointerMove={(event) => {
            if (drag.current?.pointerId !== event.pointerId) return;
            const dialog = event.currentTarget.closest('dialog');
            const bounds = dialog.getBoundingClientRect();
            if (event.clientY > bounds.bottom - 36) dialog.scrollBy(0, 12);
            else if (event.clientY < bounds.top + 36) dialog.scrollBy(0, -12);
            setDropTarget(rowAtPointer(event));
          }}
          onPointerUp={(event) => finishDrag(event, true)}
          onPointerCancel={finishDrag}
          onLostPointerCapture={finishDrag}><GripHorizontal size={19} aria-hidden="true" /></button>
      </li>)}
    </ul> : <p className="muted category-feedback">No active {kind} categories.</p>}
    <div className="dialog-actions"><button type="button" className="button secondary" disabled={request.pending} onClick={close}>Done</button></div>
  </Dialog>;
}

function EntryForm({ entry, reference, done, close, onCategoryChange, onReorder }) {
  const formId = useId();
  const [amount, setAmount] = useState(() => entry ? amountInput(entry.amount_minor) : '');
  const [amountError, setAmountError] = useState('');
  const [kind, setKind] = useState(entry?.kind || 'expense');
  const [sourceId, setSourceId] = useState(entry?.account_id?.toString() ?? '');
  const [destinationId, setDestinationId] = useState(entry?.destination_account_id?.toString() ?? '');
  const [review, setReview] = useState(null);
  const [categoryId, setCategoryId] = useState(entry?.category_id?.toString() ?? '');
  const [categoryEditor, setCategoryEditor] = useState(false);
  const submission = useRef(null);
  const request = useSave(done);
  const sameKind = entry?.kind === kind;
  const accounts = reference.accounts.filter((row) => !row.archived_at);
  const sourceOptions = entryOptions(accounts, entry?.account_id, entry?.account_name);
  const destinationOptions = entryOptions(accounts, entry?.destination_account_id, entry?.destination_account_name);
  const allCategories = reference[kind] || [];
  const activeCategories = allCategories.filter((item) => !item.archived_at);
  const originalCategory = allCategories.find((item) => item.id === entry?.category_id);
  const categories = entryOptions(activeCategories, sameKind && entry.category_id, originalCategory?.name ?? entry?.category_name);
  const categoryValue = categories.some((item) => String(item.id) === categoryId) ? categoryId : '';
  function changeAmount(event) {
    const next = event.target.value;
    if (/^[0-9]*(?:[.][0-9]{0,2})?$/.test(next)) {
      setAmount(next);
      setAmountError('');
    } else {
      setAmountError('Use digits and at most two decimal places.');
    }
  }
  function changeKind(type) {
    setKind(type);
    setCategoryId(type === entry?.kind ? String(entry.category_id ?? '') : '');
  }
  function updateCategory(category, actionType) {
    if (actionType === 'add' && category.kind === kind) {
      setCategoryId(String(category.id));
      setCategoryEditor(false);
    }
    onCategoryChange(category);
  }
  const accountDate = (id) => reference.accounts.find((account) => String(account.id) === id)?.opening_date ?? '';
  const sourceDate = accountDate(sourceId);
  const destinationDate = kind === 'transfer' ? accountDate(destinationId) : '';
  const earliestDate = sourceDate > destinationDate ? sourceDate : destinationDate;
  function save(body) {
    if (entry) {
      request.run(() => api('/transactions/' + entry.id, { method: 'PUT', body: { ...body, kind, revision: entry.revision } }), 'Transaction updated.');
      return;
    }
    const signature = JSON.stringify({ kind, ...body });
    if (submission.current?.signature !== signature) submission.current = { signature, key: crypto.randomUUID() };
    const key = submission.current.key;
    request.run(() => api('/transactions/' + kind, { method: 'POST', body, key }), 'Transaction saved.');
  }
  function submit(event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const body = {
      ...values,
      account_id: Number(values.account_id),
      category_id: values.category_id ? Number(values.category_id) : null,
      destination_account_id: values.destination_account_id ? Number(values.destination_account_id) : null,
      occurred_at_utc: entry?.occurred_at_utc ?? null,
      note: values.note.trim() || null,
    };
    if (entry) setReview(body);
    else save(body);
  }
  return <><Dialog title={entry ? 'Edit transaction' : 'New transaction'} close={close} pending={request.pending} className="transaction-dialog">
    <div hidden={review !== null}>
      <div className="transaction-hero">
      <fieldset className="segmented"><legend className="visually-hidden">Transaction type</legend>
        {kinds.map((type) => <label key={type}><input type="radio" name="transaction-kind" value={type} checked={type === kind} onChange={() => changeKind(type)} disabled={request.pending} /><span className={type}>{titleCase(type)}</span></label>)}
      </fieldset>
      <label className="transaction-amount">
        <span>Amount</span>
        <span className="transaction-amount-control"><span aria-hidden="true">₹</span>
          <input aria-label="Amount (₹)" name="amount" form={formId} inputMode="decimal" pattern={rupeePattern}
            title="Enter an amount with up to two decimal places" maxLength={24} placeholder="0.00" required
            value={amount} onChange={changeAmount}
            aria-describedby={amountError ? formId + "-amount-help" : undefined}
            style={{ width: Math.max(4, (amount || '0.00').length) + .3 + 'ch' }} />
        </span>
        {amountError && <small id={formId + '-amount-help'} className="transaction-amount-help" role="alert">{amountError}</small>}
      </label>
      </div>
      <form id={formId} onSubmit={submit} className="transaction-body"><div className="form-grid">
        <div className="transaction-description"><Field label="Description"><input name="description" placeholder="e.g. Weekly groceries" defaultValue={entry?.description} maxLength={500} required /></Field></div>
        <Field label="Transaction date"><input name="transaction_date" type="date" min={earliestDate || undefined}
          defaultValue={entry?.transaction_date ?? today()} required /></Field>
        <Field label={kind === 'transfer' ? 'From account' : 'Account'}><select name="account_id" value={sourceId} onChange={(event) => setSourceId(event.target.value)} required><option value="">Select account</option>{sourceOptions.map(option)}</select></Field>
        {kind === 'transfer' ?
          <Field label="To account"><select name="destination_account_id" value={destinationId} onChange={(event) => setDestinationId(event.target.value)} required><option value="">Select destination</option>{destinationOptions.map(option)}</select></Field> :
          <div className="category-filter">
            <Field label="Category"><select name="category_id" value={categoryValue}
              disabled={request.pending} onChange={(event) => setCategoryId(event.target.value)} required>
              <option value="">Select category</option>
              {categories.map(option)}
            </select></Field>
            <CategoryPencil disabled={request.pending} onClick={() => setCategoryEditor(true)}>Edit</CategoryPencil>
          </div>}
        <Field label="Note (optional)"><input name="note" placeholder="Add a note" defaultValue={entry?.note ?? ''} maxLength={2000} /></Field>
      </div>
      {!review && <ErrorMessage>{request.error}</ErrorMessage>}
      <div className="dialog-actions"><button className="button secondary" type="button" onClick={close} disabled={request.pending}>Cancel</button><button className="button primary" disabled={request.pending}>{request.pending ? 'Saving…' : entry ? 'Review changes' : 'Save transaction'}</button></div></form>
    </div>
    {review && <div className="transaction-body transaction-review"><p className="muted">Save the changes to this transaction? Your previous values will be kept in its audit history.</p>
      <ErrorMessage>{request.error}</ErrorMessage>
      <div className="dialog-actions"><button className="button secondary" disabled={request.pending} onClick={() => setReview(null)}>Back to edit</button><button className="button primary" disabled={request.pending} onClick={() => save(review)}>{request.pending ? 'Saving…' : 'Confirm update'}</button></div>
    </div>}
  </Dialog>
    {categoryEditor && <CategoryDialog initialKind={kind}
      income={reference.income} expense={reference.expense} onChange={updateCategory} onReorder={onReorder}
      close={() => setCategoryEditor(false)} />}
  </>;
}

export function Transactions({ version, changed, newTransaction, transactionMonth }) {
  const [initialView] = useState(() => readTransactionsView(transactionMonth));
  const [filters, setFilters] = useState(initialView.filters);
  const [searchText, setSearchText] = useState(initialView.searchText);

  useEffect(() => {
    try {
      localStorage.setItem(transactionsViewKey, JSON.stringify({
        filters: { ...filters, search: searchText },
        month: initialView.month,
      }));
    } catch {
      // Search and filtering still work when browser storage is blocked.
    }
  }, [filters, searchText, initialView.month]);
  const searchInput = useRef(null);
  const [showFilters, setShowFilters] = useState(false);
  const [exportError, setExportError] = useState('');
  const [exporting, setExporting] = useState(false);
  const [exportRange, setExportRange] = useState(null);
  const exportRequest = useRef(null);
  useEffect(() => () => exportRequest.current?.abort(), []);

  async function exportCsv(event) {
    event.preventDefault();
    if (exportRequest.current || !exportRange) return;
    if (exportRange.start && exportRange.end && exportRange.start > exportRange.end) {
      setExportError('From date must be on or before To date.');
      return;
    }
    const controller = new AbortController();
    exportRequest.current = controller;
    setExporting(true);
    setExportError('');
    try {
      await downloadTransactions({ ...filters, ...exportRange, search: searchText.trim() }, controller.signal);
      if (!controller.signal.aborted) setExportRange(null);
    } catch (error) {
      if (!controller.signal.aborted) setExportError('Could not download transactions. ' + error.message);
    } finally {
      exportRequest.current = null;
      if (!controller.signal.aborted) setExporting(false);
    }
  }
  const filtersToggle = useRef(null);
  const [cursors, setCursors] = useState([null]);
  const [dialog, setDialog] = useState(() => newTransaction ? { type: 'create' } : null);
  const [categoryChanges, setCategoryChanges] = useState([]);
  const [categoryOrder, setCategoryOrder] = useState(readCategoryOrder);
  function saveCategoryOrder(kind, ids) {
    const order = { ...categoryOrder, [kind]: ids };
    setCategoryOrder(order);
    try {
      localStorage.setItem(categoryOrderKey, JSON.stringify(order));
      return true;
    } catch {
      return false;
    }
  }
  function onCategoryChange(category) {
    setCategoryChanges((changes) => [...changes.filter((item) => item.id !== category.id), category]);
  }
  const reference = useLoad(async (signal) => {
    const [accounts, income, expense] = await Promise.all([
      api('/accounts', { query: { include_archived: true }, signal }),
      api('/categories/income', { query: { include_archived: true }, signal }),
      api('/categories/expense', { query: { include_archived: true }, signal }),
    ]);
    return { accounts, income, expense };
  }, [version]);
  function currentCategories(kind) {
    const updates = categoryChanges.filter((item) => item.kind === kind);
    const unchanged = (reference.data?.[kind] || []).filter((item) => !updates.some((update) => update.id === item.id));
    const positions = new Map(categoryOrder[kind].map((id, index) => [id, index]));
    const position = (item) => positions.get(item.id) ?? positions.size;
    return [...unchanged, ...updates].sort((first, second) =>
      position(first) - position(second) || first.name.localeCompare(second.name));
  }
  const income = currentCategories('income');
  const expense = currentCategories('expense');
  const cursor = cursors.at(-1);
  const state = useLoad((signal) => api('/transactions', { query: { ...filters, limit: 10, cursor }, signal }), [filters, cursor, version, categoryChanges]);
  function changeField(event) {
    const { name, value } = event.target;
    setCursors([null]);
    setFilters((previous) => {
      const next = { ...previous, [name]: value };
      if (name === 'kind') next.category_id = '';
      // Keep the changed bound and clear the older one if they cross.
      if (next.start && next.end && next.start > next.end) {
        if (name === 'start') next.end = '';
        if (name === 'end') next.start = '';
      }
      return next;
    });
  }
  useEffect(() => {
    const query = searchText.trim();
    if (query === filters.search) return;
    const timer = setTimeout(() => {
      setCursors([null]);
      setFilters((previous) => ({ ...previous, search: query }));
    }, 250);
    return () => clearTimeout(timer);
  }, [searchText, filters.search]);
  function clearSearch() {
    setSearchText('');
    setFilters((previous) => previous.search ? { ...previous, search: '' } : previous);
    setCursors([null]);
    searchInput.current?.focus();
  }
  function removeFilter(keys) {
    setFilters((previous) => {
      const next = { ...previous };
      keys.forEach((key) => { next[key] = ''; });
      return next;
    });
    setCursors([null]);
    filtersToggle.current?.focus();
  }
  function clearFilters() {
    setFilters({ ...emptyFilters, search: searchText.trim() });
    setCursors([null]);
  }
  function close() {
    setDialog(null);
    if (window.location.hash === '#transactions/new') window.location.replace('#transactions');
  }
  const done = (message) => { close(); setCursors([null]); changed(message); };
  const categories = filters.kind === 'income' ? income : filters.kind === 'expense' ? expense : [...income, ...expense];
  const account = reference.data?.accounts.find((item) => String(item.id) === filters.account_id);
  const selectedCategory = categories.find((item) => String(item.id) === filters.category_id);
  const dateRange = filters.start && filters.end ? dateLabel(filters.start) + ' – ' + dateLabel(filters.end)
    : filters.start ? 'From ' + dateLabel(filters.start)
    : filters.end ? 'Through ' + dateLabel(filters.end) : '';
  const activeFilters = [
    dateRange && { name: 'Date', value: dateRange, keys: ['start', 'end'] },
    filters.kind && { name: 'Type', value: titleCase(filters.kind), keys: ['kind'] },
    filters.account_id && { name: 'Account', value: account?.name ?? filters.account_id, keys: ['account_id'] },
    filters.category_id && { name: 'Category', value: selectedCategory?.name ?? filters.category_id, keys: ['category_id'] },
  ].filter(Boolean);
  const filterCount = activeFilters.length;
  return <>
    <PageTitle title="Transactions">
      <AddButton onClick={() => setDialog({ type: 'create' })}>New transaction</AddButton>
    </PageTitle>
    <section className="panel filters">
      <div className="search-row">
        <div className="search">
          <input ref={searchInput} type="search" name="search" aria-label="Search transactions" placeholder="Search transactions…" maxLength={200}
            value={searchText} onChange={(event) => setSearchText(event.target.value)} />
          <Search className="search-icon" size={17} aria-hidden="true" />
          {(searchText || filters.search) && <button type="button" className="icon-button search-clear"
            onClick={clearSearch} title="Clear search" aria-label="Clear search"><X size={15} aria-hidden="true" /></button>}
        </div>
        <button ref={filtersToggle} type="button" className="button secondary filters-toggle" aria-expanded={showFilters} aria-controls="transaction-filters"
          onClick={() => setShowFilters(!showFilters)}><SlidersHorizontal size={16} aria-hidden="true" /> Filters{filterCount > 0 && ' (' + filterCount + ')'}</button>
        {filterCount > 0 && <button type="button" className="icon-button" onClick={clearFilters}
          title="Reset filters" aria-label="Reset filters"><RotateCcw size={17} aria-hidden="true" /></button>}
        <button type="button" className="icon-button" onClick={() => { setExportError(''); setExportRange({ start: filters.start, end: filters.end }); }} disabled={exporting}
          title="Download transactions CSV" aria-label="Download transactions CSV" aria-busy={exporting}>
          <Download size={17} aria-hidden="true" />
        </button>
      </div>
      {filterCount > 0 && <ul className="filter-chips" aria-label="Active filters">
        {activeFilters.map(({ name, value, keys }) => <li key={name}>
          <button type="button" className="filter-chip" aria-label={'Remove ' + name.toLowerCase() + ' filter: ' + value}
            onClick={() => removeFilter(keys)}>
            <span><strong>{name}:</strong> {value}</span><X size={13} aria-hidden="true" />
          </button>
        </li>)}
      </ul>}
      <div id="transaction-filters" hidden={!showFilters}>
        <div className="filter-grid">
          <Field label="From date"><input name="start" type="date" value={filters.start} onChange={changeField} /></Field>
          <Field label="To date"><input name="end" type="date" min={filters.start || undefined} value={filters.end} onChange={changeField} /></Field>
          <Field label="Type"><select name="kind" value={filters.kind} onChange={changeField}><option value="">All types</option>{kinds.map((type) => <option key={type} value={type}>{titleCase(type)}</option>)}</select></Field>
          <Field label="Account"><select name="account_id" value={filters.account_id} onChange={changeField}><option value="">All accounts</option>{reference.data?.accounts.map(option)}</select></Field>
          <div className="category-filter">
            <Field label="Category"><select name="category_id" value={filters.category_id} disabled={filters.kind === 'transfer'} onChange={changeField}>
              <option value="">All categories</option>
              {filters.kind !== 'transfer' && categories.map((item) => option({ ...item, name: item.archived_at ? item.name + ' (inactive)' : item.name }))}
            </select></Field>
            <CategoryPencil disabled={!reference.data} onClick={() => {
              const category = categories.find((item) => String(item.id) === filters.category_id && !item.archived_at);
              setDialog({ type: 'categories', kind: category?.kind ?? (filters.kind === 'income' ? 'income' : 'expense') });
            }} />
          </div>
        </div>
      </div>
    </section>
    {reference.error && !dialog && <LoadState state={reference} />}
    {state.data ? <section className="panel table-panel transaction-history">
      <div className="section-heading"><h2>Transaction history</h2></div>
      <TransactionTable entries={state.data.items} edit={(entry) => setDialog({ type: 'edit', entry })} voidEntry={(entry) => setDialog({ type: 'void', entry })} />
      <div className="pagination"><span>Page {cursors.length}</span><button className="button secondary" disabled={cursors.length === 1} onClick={() => setCursors(cursors.slice(0, -1))}><ChevronLeft size={16} /> Previous</button><button className="button primary" disabled={!state.data.next_cursor} onClick={() => setCursors([...cursors, state.data.next_cursor])}>Next <ChevronRight size={16} /></button></div>
    </section> : <LoadState state={state} />}
    {exportRange && <Dialog title="Export transactions" pending={exporting} close={() => setExportRange(null)} className="export-dialog">
      <p className="export-form-intro">Choose the dates to export</p>
      <form className="export-form" onSubmit={exportCsv}>
        <div className="form-grid">
          <Field label="From date"><input type="date" value={exportRange.start} max={exportRange.end || undefined} disabled={exporting}
            onChange={event => { setExportRange(previous => ({ ...previous, start: event.target.value })); setExportError(''); }} /></Field>
          <Field label="To date"><input type="date" value={exportRange.end} min={exportRange.start || undefined} disabled={exporting}
            onChange={event => { setExportRange(previous => ({ ...previous, end: event.target.value })); setExportError(''); }} /></Field>
        </div>
        <p className="muted">Your search and other filters apply. Leave dates blank for all matching transactions.</p>
        <ErrorMessage>{exportError}</ErrorMessage>
        <div className="dialog-actions">
          <button type="button" className="button secondary" onClick={() => setExportRange(null)} disabled={exporting}>Cancel</button>
          <button className="button primary" disabled={exporting}>{exporting ? 'Exporting…' : 'Export CSV'}</button>
        </div>
      </form>
    </Dialog>}
    {dialog?.type === 'categories' && <CategoryDialog initialKind={dialog.kind}
      income={income} expense={expense} close={close} onChange={onCategoryChange} onReorder={saveCategoryOrder} />}
    {dialog?.type === 'void' ? <Confirm title="Delete this transaction?" action="Delete transaction" message="Transaction deleted. History preserved." done={done} close={close} save={() => api('/transactions/' + dialog.entry.id + '/void', { method: 'POST', body: { revision: dialog.entry.revision } })} /> :
      dialog && dialog.type !== 'categories' && (reference.data ? <EntryForm entry={dialog.entry} reference={{ ...reference.data, income, expense }} close={close} done={done} onCategoryChange={onCategoryChange} onReorder={saveCategoryOrder} /> : <Dialog title="New transaction" close={close}><LoadState state={reference} /></Dialog>)}
  </>;
}
