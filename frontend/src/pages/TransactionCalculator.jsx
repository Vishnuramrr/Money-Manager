import { useEffect, useRef, useState } from 'react';
import { PageTitle } from '../ui';
import { Calculator } from 'lucide-react';

const initial = () => ({ display: '0', stored: null, operation: null, replace: true, error: '' });
const paise = value => {
  const negative = value.startsWith('-');
  const [whole, fraction = ''] = value.replace('-', '').split('.');
  return (BigInt(whole || '0') * 100n + BigInt(fraction.padEnd(2, '0'))) * (negative ? -1n : 1n);
};
const rounded = (numerator, denominator) => {
  const negative = (numerator < 0n) !== (denominator < 0n);
  const n = numerator < 0n ? -numerator : numerator;
  const d = denominator < 0n ? -denominator : denominator;
  return ((n * 2n + d) / (d * 2n)) * (negative ? -1n : 1n);
};
const text = value => {
  const n = value < 0n ? -value : value;
  return (value < 0n ? '-' : '') + n / 100n + (n % 100n === 0n ? '' : '.' + (n % 100n).toString().padStart(2, '0'));
};
function calculate(left, operation, right) {
  if (operation === '+') return left + right;
  if (operation === '-') return left - right;
  if (operation === '*') return rounded(left * right, 100n);
  if (right === 0n) throw new Error('Cannot divide by zero.');
  return rounded(left * 100n, right);
}
const keys = [['C', 'Clear'], ['⌫', 'Backspace'], ['±', 'Change sign'], ['÷', 'Divide', '/'], ['7'], ['8'], ['9'], ['×', 'Multiply', '*'], ['4'], ['5'], ['6'], ['−', 'Subtract', '-'], ['1'], ['2'], ['3'], ['+', 'Add'], ['0'], ['.', 'Decimal point'], ['=', 'Equals']];

export function TransactionCalculator({ displayRef }) {
  const [state, setState] = useState(initial);
  const localDisplay = useRef(null);
  const outputRef = displayRef || localDisplay;
  function press(key) {
    setState(current => {
      if (key === 'C') return initial();
      const previous = current.error ? initial() : current;
      if (/^[0-9.]$/.test(key)) {
        let value = previous.replace ? (key === '.' ? '0.' : key) : previous.display;
        if (!previous.replace) {
          if (key === '.' && value.includes('.')) return previous;
          if (value.includes('.') && key !== '.' && value.split('.')[1].length >= 2) return previous;
          value = value === '0' && key !== '.' ? key : value + key;
        }
        if (value.replace(/[-.]/g, '').length > 20) return previous;
        return { ...previous, display: value, replace: false };
      }
      if (key === '⌫') return { ...previous, display: previous.replace ? '0' : previous.display.slice(0, -1).replace(/^-$/, '') || '0', replace: false };
      if (key === '±') return { ...previous, display: paise(previous.display) === 0n ? previous.display : previous.display.startsWith('-') ? previous.display.slice(1) : '-' + previous.display };
      if (key === '=' && (previous.operation === null || previous.replace)) return previous;
      try {
        const value = paise(previous.display);
        const result = previous.operation && previous.stored !== null && !previous.replace ? calculate(previous.stored, previous.operation, value) : value;
        const display = text(result);
        if (display.length > 25) throw new Error('Result is too large.');
        return { display, stored: key === '=' ? null : result, operation: key === '=' ? null : key, replace: true, error: '' };
      } catch (error) { return { ...initial(), error: error.message }; }
    });
  }
  function keyboard(event) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    // Preserve native activation when a button is reached with Tab.
    if (event.target.closest('button') && (event.key === ' ' || (event.key === 'Enter' && event.code !== 'NumpadEnter'))) return;
    const numpad = { NumpadAdd: '+', NumpadSubtract: '-', NumpadMultiply: '*', NumpadDivide: '/', NumpadDecimal: '.', NumpadEnter: '=' };
    const key = /^Numpad[0-9]$/.test(event.code) ? event.code.slice(-1) : numpad[event.code]
      || (event.key === 'Enter' ? '=' : event.key === 'Escape' || event.key === 'Delete' ? 'C' : event.key === 'Backspace' ? '⌫' : event.key);
    if (/^[0-9.+*/=-]$/.test(key) || key === 'C' || key === '⌫') { event.preventDefault(); press(key); }
  }
  return <section id="transaction-calculator" className="panel transaction-calculator" aria-labelledby="transaction-calculator-title" onKeyDown={keyboard}>
    <header className="calculator-header"><Calculator size={20} aria-hidden="true" /><h2 id="transaction-calculator-title">Calculator</h2></header>
    <div className="calculator-body">
    <output ref={outputRef} className="calculator-display" aria-label="Calculator display" aria-live="polite" tabIndex={0}>{state.display}</output>
    {state.error && <p className="calculator-error" role="alert">{state.error}</p>}
    <div className="calculator-keys">{keys.map(([label, name, value]) => <button type="button" key={label} aria-label={name || label}
      className={'calculator-key' + (label === '=' ? ' calculator-equals' : '') + (['+', '−', '×', '÷'].includes(label) ? ' calculator-operator' : '')}
      aria-pressed={['+', '−', '×', '÷'].includes(label) ? state.operation === (value || label) : undefined}
      onClick={() => { press(value || label); outputRef.current?.focus({ preventScroll: true }); }}>{label}</button>)}</div>
    </div>
  </section>;
}

export function CalculatorPage() {
  const display = useRef(null);
  useEffect(() => { display.current?.focus({ preventScroll: true }); }, []);
  return <div className="calculator-page"><PageTitle title="Calculator" /><TransactionCalculator displayRef={display} /></div>;
}
