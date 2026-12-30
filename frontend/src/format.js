const grouped = new Intl.NumberFormat('en-IN');
const dayFormatter = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const monthFormatter = new Intl.DateTimeFormat('en-IN', { month: 'long', year: 'numeric', timeZone: 'UTC' });
const indiaDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit' });

export const today = () => indiaDay.format(new Date());
export const currentMonth = () => today().slice(0, 7);
export function monthBounds(month) {
  if (!/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(month) || month.startsWith('0000')) return null;
  const start = month + '-01';
  const last = new Date(start + 'T00:00:00Z');
  last.setUTCMonth(last.getUTCMonth() + 1, 0);
  return { start, end: last.toISOString().slice(0, 10) };
}

export const monthParam = (month) => ({ month: month + '-01' });
export const monthLabel = (month) => monthFormatter.format(new Date(month + '-01T00:00:00Z'));
export const dateLabel = (day) => dayFormatter.format(new Date(day + 'T00:00:00Z'));

function parts(paise) {
  const value = BigInt(paise);
  const absolute = value < 0n ? -value : value;
  return [value < 0n, absolute / 100n, (absolute % 100n).toString().padStart(2, '0')];
}

export function money(paise) {
  if (paise == null) return '—';
  const [negative, rupees, fraction] = parts(paise);
  return (negative ? '−' : '') + '₹' + grouped.format(rupees) + '.' + fraction;
}

export function amountInput(paise) {
  const [negative, rupees, fraction] = parts(paise);
  return (negative ? '-' : '') + rupees + '.' + fraction;
}

// Only chart coordinates use Number. Labels and all ledger values use exact paise.
export const chartValue = (paise) => Number(paise) / 100;
export const positive = (value) => value != null && BigInt(value) > 0n;
