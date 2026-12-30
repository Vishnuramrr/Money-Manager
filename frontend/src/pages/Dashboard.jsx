import { FinancialInsights } from './FinancialInsights';
import { Plus } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import { api } from '../api';
import { dateLabel, money, monthParam } from '../format';
import { LoadState, MonthPicker, PageTitle, useLoad } from '../ui';

const colors = ['#7939e8', '#10b981', '#f77924', '#4488f3', '#ea4995', '#e9ae04', '#0bb9cd', '#c42beb'];

function Metric({ label, value, tone, detail }) {
  return <article className={'metric panel ' + tone}>
    <h2 className="metric-label">{label}</h2>
    <strong>{money(value)}</strong>
    {detail && <small className="metric-detail">{detail}</small>}
  </article>;
}

function shareLabel(paise, total) {
  const tenth = total > 0n ? (BigInt(paise) * 1000n + total / 2n) / total : 0n;
  return (tenth / 10n) + '.' + (tenth % 10n) + '%';
}

function calloutLines(name, width) {
  const limit = Math.max(5, Math.floor(width / 6.3));
  const words = name.split(/\s+/).flatMap((word) => Array.from({ length: Math.ceil(word.length / limit) }, (_, i) => word.slice(i * limit, (i + 1) * limit)));
  const lines = [];
  for (const word of words) {
    if (lines.length && (lines.at(-1) + ' ' + word).length <= limit) lines[lines.length - 1] += ' ' + word;
    else lines.push(word);
  }
  return lines.length > 3 ? [...lines.slice(0, 2), lines[2].slice(0, -1) + '…'] : lines;
}

function CategoryPie({ categories, total, kind, activeId, setActiveId, selectCategory, clearSelection }) {
  const ref = useRef(null);
  const [width, setWidth] = useState(420);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(220, entry.contentRect.width)));
    observer.observe(ref.current.parentElement);
    return () => observer.disconnect();
  }, []);
  const radius = Math.min(128, Math.max(40, (width - 160) / 2));
  const gap = 12;
  let angle = -Math.PI / 2;
  const slices = categories.map((row, index) => {
    const start = angle;
    const fraction = Number(BigInt(row.spent_minor) * 1000000000000n / total) / 1000000000000;
    angle = index === categories.length - 1 ? Math.PI * 1.5 : angle + fraction * Math.PI * 2;
    const mid = (start + angle) / 2;
    return { ...row, start, end: angle, mid, side: Math.cos(mid) < 0 ? -1 : 1,
      color: colors[index % colors.length], share: shareLabel(row.spent_minor, total) };
  });
  const groups = [-1, 1].map((side) => slices.filter((slice) => slice.side === side));
  const desired = groups.map((group) => group.length ? Math.min(150, Math.max(50, ...group.map((slice) => slice.category_name.length * 6.3 + 6))) : 0);
  const available = width - radius * 2 - gap * 2 - 16;
  const scale = Math.min(1, available / Math.max(1, desired[0] + desired[1]));
  const labelWidths = desired.map((value) => value * scale);
  const inset = 8 + Math.max(0, available - labelWidths[0] - labelWidths[1]) / 2;
  const cx = inset + labelWidths[0] + gap + radius;
  for (const slice of slices) {
    slice.lines = calloutLines(slice.category_name, labelWidths[slice.side < 0 ? 0 : 1]);
    slice.height = (slice.lines.length + 1) * 13 + 4;
  }
  const height = Math.max(280, radius * 2 + 40, ...groups.map((group) => group.reduce((sum, slice) => sum + slice.height + 4, 24)));
  const cy = height / 2;
  for (const group of groups) {
    group.sort((a, b) => Math.sin(a.mid) - Math.sin(b.mid));
    let top = 12;
    for (const slice of group) {
      slice.y = Math.max(top, cy + Math.sin(slice.mid) * (radius + 14) - slice.height / 2);
      top = slice.y + slice.height + 4;
    }
    let bottom = height - 12;
    for (const slice of [...group].reverse()) {
      slice.y = Math.min(slice.y, bottom - slice.height);
      bottom = slice.y - 4;
    }
  }
  const point = (value, distance = radius) => [cx + Math.cos(value) * distance, cy + Math.sin(value) * distance];
  const active = slices.find((slice) => slice.category_id === activeId);
  return <><svg ref={ref} className="category-summary-pie" viewBox={'0 0 ' + width + ' ' + height} style={{ height }} role="img"
    onPointerLeave={event => { if (event.pointerType !== 'touch') setActiveId(null); }}
    aria-label={(kind === 'expense' ? 'Expense' : 'Income') + ' category pie: ' + categories.map((row) => row.category_name + ' ' + money(row.spent_minor)).join(', ')}>
    {slices.map((slice) => {
      const description = slice.category_name + ' ' + money(slice.spent_minor) + ' · ' + slice.share;
      const selected = activeId === slice.category_id;
      const props = { fill: slice.color, stroke: selected ? 'var(--ink)' : 'var(--surface)', strokeWidth: selected ? 4 : 1,
        transform: selected ? 'translate(' + Math.cos(slice.mid) * 8 + ' ' + Math.sin(slice.mid) * 8 + ')' : undefined,
        opacity: activeId !== null && !selected ? .3 : 1, className: 'pie-slice' + (selected ? ' is-active' : ''),
        tabIndex: 0, role: 'button', 'aria-label': description, 'aria-pressed': selected, style: { outline: 'none' },
        onPointerEnter: (event) => { if (event.pointerType !== 'touch') setActiveId(slice.category_id); },
        onClick: () => selectCategory(slice.category_id), onFocus: () => setActiveId(slice.category_id),
        onBlur: () => setActiveId((current) => current === slice.category_id ? null : current),
        onKeyDown: (event) => {
          if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); selectCategory(slice.category_id); }
          if (event.key === 'Escape') { event.preventDefault(); clearSelection(); event.currentTarget.blur(); }
        } };
      return slices.length === 1
        ? <circle key={slice.category_id} {...props} cx={cx} cy={cy} r={radius} />
        : <path key={slice.category_id} {...props} d={'M ' + cx + ' ' + cy + ' L ' + point(slice.start).join(' ') + ' A ' + radius + ' ' + radius + ' 0 ' + (slice.end - slice.start > Math.PI ? 1 : 0) + ' 1 ' + point(slice.end).join(' ') + ' Z'} />;
    })}
    {slices.map((slice) => {
      const x = slice.side < 0 ? cx - radius - gap : cx + radius + gap;
      const endX = x + (slice.side < 0 ? 3 : -3);
      return <g key={'callout-' + slice.category_id} className={'pie-callout' + (activeId === slice.category_id ? ' is-active' : '')} opacity={activeId !== null && activeId !== slice.category_id ? .45 : 1} aria-hidden="true">
        <polyline points={[point(slice.mid, activeId === slice.category_id ? radius + 8 : radius), point(slice.mid, radius + 10), [endX, slice.y + slice.height / 2]].map((p) => p.join(',')).join(' ')} fill="none" stroke={slice.color} strokeWidth={activeId === slice.category_id ? 2 : 1} />
        <text x={x} y={slice.y + 12} textAnchor={slice.side < 0 ? 'end' : 'start'}><title>{slice.category_name}</title>
          {slice.lines.map((line, index) => <tspan key={index} x={x} dy={index ? 13 : 0}>{line}</tspan>)}
          <tspan className="pie-callout-share" x={x} dy="13">{slice.share}</tspan>
        </text>
      </g>;
    })}
  </svg>
    {active && <div className="pie-slice-tooltip" role="status"><strong>{active.category_name}</strong><span>{money(active.spent_minor)}</span></div>}
  </>;
}

function CategoryBreakdown({ rows, kind }) {
  const containerRef = useRef(null);
  const [hoverId, setActiveId] = useState(null);
  const [pinnedId, setPinnedId] = useState(null);
  const activeId = hoverId ?? pinnedId;
  const selectCategory = id => { setPinnedId(id); setActiveId(id); };
  const clearSelection = () => { setPinnedId(null); setActiveId(null); };
  useEffect(() => { setPinnedId(null); setActiveId(null); }, [rows, kind]);
  useEffect(() => {
    const dismiss = (event) => { if (!containerRef.current?.contains(event.target)) { setPinnedId(null); setActiveId(null); } };
    document.addEventListener('pointerdown', dismiss);
    return () => document.removeEventListener('pointerdown', dismiss);
  }, []);
  const categories = rows.filter((row) => BigInt(row.spent_minor) > 0n);
  const total = categories.reduce((sum, row) => sum + BigInt(row.spent_minor), 0n);
  if (!categories.length) return <p className="category-breakdown-empty muted">{kind === 'expense' ? 'No expenses recorded this month.' : 'No income recorded this month.'}</p>;
  return <div ref={containerRef} className="category-breakdown-layout">
    <div className="category-pie-visual"><CategoryPie categories={categories} total={total} kind={kind} activeId={activeId} setActiveId={setActiveId} selectCategory={selectCategory} clearSelection={clearSelection} /></div>
    <ul className="category-legend category-breakdown-list" aria-label={kind === 'expense' ? 'Category spending' : 'Category income'}>
    {categories.map((row, index) => <li key={row.category_id} style={{ '--category-color': colors[index % colors.length] }}>
      <button type="button" className={'category-row-button' + (activeId === row.category_id ? ' is-active' : '')}
        aria-pressed={activeId === row.category_id} onClick={() => selectCategory(row.category_id)}
        onPointerEnter={(event) => { if (event.pointerType !== 'touch') setActiveId(row.category_id); }}
        onPointerLeave={(event) => { if (event.pointerType !== 'touch') setActiveId(null); }}
        onFocus={() => setActiveId(row.category_id)}
        onBlur={() => setActiveId(current => current === row.category_id ? null : current)}
        onKeyDown={(event) => { if (event.key === 'Escape') { event.preventDefault(); clearSelection(); event.currentTarget.blur(); } }}>
        <span className="category-legend-label"><i aria-hidden="true" /><span>{row.category_name}</span></span>
        <strong>{money(row.spent_minor)}</strong>
      </button>
    </li>)}
    </ul>
  </div>;
}

function IncomeCategories({ month, version }) {
  const state = useLoad((signal) => api('/dashboard/categories', { query: { ...monthParam(month), kind: 'income' }, signal }), [month, version]);
  return state.data ? <CategoryBreakdown rows={state.data} kind="income" /> : <LoadState state={state} />;
}

function SpendingChart({ data, month, version }) {
  const [kind, setKind] = useState('expense');
  const id = useId();
  function navigateTab(event) {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === 'Home' ? 'income' : event.key === 'End' ? 'expense' : kind === 'income' ? 'expense' : 'income';
    setKind(next);
    document.getElementById(id + '-' + next)?.focus();
  }
  return <section className="panel chart-card category-breakdown-card">
    <div className="section-heading"><h2>Category</h2></div>
    <div className="category-chart-tabs" role="tablist" aria-label="Category chart">
      {[['income', 'Income', data.income_minor], ['expense', 'Expenses', data.expense_minor]].map(([value, label, amount]) =>
        <button key={value} id={id + '-' + value} role="tab" type="button" aria-selected={kind === value}
          aria-controls={id + '-panel'} tabIndex={kind === value ? 0 : -1} onClick={() => setKind(value)} onKeyDown={navigateTab}>
          <span>{label}</span><strong>{money(amount)}</strong>
        </button>)}
    </div>
    <div role="tabpanel" id={id + '-panel'} aria-labelledby={id + '-' + kind}>
      {kind === 'expense' ? <CategoryBreakdown rows={data.expense_breakdown} kind="expense" /> : <IncomeCategories month={month} version={version} />}
    </div>
  </section>;
}

export function Dashboard({ version, month, setMonth, themeToggle }) {
  const state = useLoad((signal) => api('/dashboard', { query: monthParam(month), signal }), [month, version]);
  const data = state.data;
  return <>
    <PageTitle title="Financial overview">
      <div className="dashboard-period">
        {themeToggle}
        <MonthPicker month={month} onChange={setMonth} />
      </div>
      <a className="button primary" href="#transactions/new"><Plus size={16} aria-hidden="true" /> New transaction</a>
    </PageTitle>
    {data ? <>
      <div className="metric-grid">
        <Metric label="Total balance" value={data.total_balance_minor} tone="metric-balance"
          detail={'As of ' + dateLabel(data.balance_as_of)} />
        <Metric label="Monthly income" value={data.income_minor} tone="metric-income" />
        <Metric label="Monthly expenses" value={data.expense_minor} tone="metric-expenses" />
        <section className="metric panel metric-overage" aria-labelledby="dashboard-budget-title">
          <h2 id="dashboard-budget-title" className="metric-label">
            <a href="#accounts?tab=budgets">Over budget this month</a>
          </h2>
          <strong>{money(data.overall_budget.overage_minor)}</strong>
        </section>
      </div>
      <SpendingChart data={data} month={month} version={version} />
      <FinancialInsights month={month} version={version} />
    </> : <LoadState state={state} />}
  </>;
}
