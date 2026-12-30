import { useEffect, useRef, useState } from 'react';
import { money, monthLabel } from '../format';
const incomeColor = '#10B981', expenseColor = '#F43F5E';
const shortMonth = new Intl.DateTimeFormat('en-IN', { month: 'short', timeZone: 'UTC' });
const compact = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', notation: 'compact', maximumFractionDigits: 1 });
const tickLabel = (value) => value < 10000000n ? money(value) : compact.format(Number(value) / 100);

export function SpendingTrend({ series }) {
  const ref = useRef(null);
  const [width, setWidth] = useState(720);
  const [selected, setSelected] = useState(Math.max(0, series.length - 1));
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(220, entry.contentRect.width)));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => setSelected(Math.max(0, series.length - 1)), [series]);
  const largest = series.reduce((max, row) => [max, BigInt(row.expense_minor), BigInt(row.income_minor)].reduce((a, b) => a > b ? a : b), 0n);
  const rough = largest > 0n ? (largest + 3n) / 4n : 2500n;
  const magnitude = 10n ** BigInt(rough.toString().length - 1);
  const step = [1n, 2n, 5n, 10n].map(n => n * magnitude).find(n => n >= rough);
  const maximum = step * 4n;
  const ticks = [0n, step, step * 2n, step * 3n, maximum];
  const left = Math.min(110, Math.max(70, ...ticks.map(n => tickLabel(n).length * 6 + 10)));
  const labelWidth = Math.max(78, ...series.flatMap(row => [money(row.income_minor).length, money(row.expense_minor).length]).map(length => length * 6));
  const plotWidth = Math.max(width, left + series.length * (labelWidth * 2 + 24) + 24);
  const right = plotWidth - 24, top = 28, bottom = 262;
  const y = value => bottom - Number(BigInt(value) * 1000000n / maximum) / 1000000 * (bottom - top);
  const slot = (right - left) / Math.max(1, series.length);
  const barWidth = Math.min(52, (slot - 24) / 2);
  const points = series.map((row, index) => ({ ...row, x: left + (index + .5) * slot }));
  const active = points[Math.min(selected, points.length - 1)];
  return <figure ref={ref} className="spending-trend-figure monthly-bar-figure">
    {points.length ? <>
      <div className="daily-cashflow-key" aria-label="Chart series"><span><i style={{ background: incomeColor }} aria-hidden="true" />Income</span><span><i style={{ background: expenseColor }} aria-hidden="true" />Expenses</span></div>
      <div className="trend-graph-scroll" tabIndex={0} role="region" aria-label="Monthly income and expense graph">
        <svg className="spending-trend-graph" viewBox={`0 0 ${plotWidth} 310`} style={{ height: 310, width: plotWidth }} role="img" aria-label="Monthly income and expense bar chart">
          {ticks.map(n => <g key={String(n)} className="trend-axis"><line x1={left} x2={right} y1={y(n)} y2={y(n)} /><text x={left - 10} y={y(n) + 4} textAnchor="end">{tickLabel(n)}</text></g>)}
          <line className="monthly-bar-baseline" x1={left} x2={right} y1={bottom} y2={bottom} />
          {points.map((p, i) => <g key={p.month}>
            <g className="monthly-bar-target" tabIndex={0} role="button" aria-label={`${monthLabel(p.month.slice(0, 7))}: income ${money(p.income_minor)}, expenses ${money(p.expense_minor)}`} aria-pressed={i === selected}
              onFocus={() => setSelected(i)} onPointerEnter={e => { if (e.pointerType !== 'touch') setSelected(i); }} onClick={() => setSelected(i)}
              onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelected(i); } }}>
              <rect className="monthly-bar-hit" x={p.x - slot / 2 + 2} y={top} width={slot - 4} height={bottom - top} fill="transparent" />
              <rect className="monthly-income-bar" x={p.x - barWidth - 4} y={y(p.income_minor)} width={barWidth} height={bottom - y(p.income_minor)} fill={incomeColor}><title>Income {money(p.income_minor)}</title></rect>
              <rect className="monthly-expense-bar" x={p.x + 4} y={y(p.expense_minor)} width={barWidth} height={bottom - y(p.expense_minor)} fill={expenseColor}><title>Expenses {money(p.expense_minor)}</title></rect>
            </g>
            <text className="monthly-bar-amount" x={p.x - 4} y={y(p.income_minor) - 8} textAnchor="end">{money(p.income_minor)}</text>
            <text className="monthly-bar-amount" x={p.x + 4} y={y(p.expense_minor) - 8} textAnchor="start">{money(p.expense_minor)}</text>
            <text className="trend-month" x={p.x} y="285" textAnchor="middle">{shortMonth.format(new Date(p.month + 'T00:00:00Z'))}</text>
            {points.length > 1 && <text className="trend-month" x={p.x} y="301" textAnchor="middle">{p.month.slice(0, 4)}</text>}
          </g>)}
        </svg>
      </div>
      <figcaption className="monthly-bar-selection visually-hidden" aria-live="polite"><strong>{monthLabel(active.month.slice(0, 7))}{active.partial ? ' · Partial' : ''}</strong><span>Income <b>{money(active.income_minor)}</b></span><span>Expenses <b>{money(active.expense_minor)}</b></span></figcaption>
      <ul className="visually-hidden" aria-label="Monthly cash flow values">{series.map(row => <li key={row.month}>{monthLabel(row.month.slice(0, 7))}: income {money(row.income_minor)}, expenses {money(row.expense_minor)}</li>)}</ul>
    </> : <p className="muted">No monthly data in this period.</p>}
  </figure>;
}
