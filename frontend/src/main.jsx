import { lazy, Suspense, useEffect, useLayoutEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Calculator, ArrowLeftRight, ChartNoAxesCombined, CircleCheck, LayoutDashboard, MessageCircle, Moon, MoreHorizontal, Settings2, Sun, Wallet, X } from 'lucide-react';
import { currentMonth } from './format';
import { Accounts } from './pages/Accounts';
import { LoadState } from './ui';
import { Preferences } from './pages/Preferences';
import { Transactions } from './pages/Transactions';
import { CalculatorPage } from './pages/TransactionCalculator';
import './styles.css';

const Dashboard = lazy(() => import('./pages/Dashboard').then((module) => ({ default: module.Dashboard })));

const Chat = lazy(() => import('./pages/Chat').then((module) => ({ default: module.Chat })));

const pages = {
  dashboard: ['Dashboard', LayoutDashboard, Dashboard],
  accounts: ['Accounts', Wallet, Accounts],
  transactions: ['Transactions', ArrowLeftRight, Transactions],
  calculator: ['Calculator', Calculator, CalculatorPage],
  chat: ['AI Chat', MessageCircle, Chat],
  settings: ['Settings', Settings2, Preferences],
};
const route = () => {
  const hash = window.location.hash.slice(1);
  const [path] = hash.split('?');
  if (path === 'budgets') return 'accounts?tab=budgets';
  if (path === 'transactions' || path === 'accounts') return hash;
  return path === 'transactions/new' || Object.hasOwn(pages, path) ? path : 'dashboard';
};

const themeKey = 'smart-finance-theme';

function initialTheme() {
  try {
    return localStorage.getItem(themeKey) === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

function App() {
  const [theme, setTheme] = useState(initialTheme);
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem(themeKey, theme);
    } catch {
      // The theme still works for this session when browser storage is blocked.
    }
  }, [theme]);
  const dark = theme === 'dark';
  const ThemeIcon = dark ? Sun : Moon;
  const themeAction = dark ? 'Switch to light mode' : 'Switch to dark mode';
  const [routeKey, setRouteKey] = useState(route);
  const [path, query] = routeKey.split('?');
  const newTransaction = path === 'transactions/new';
  const page = newTransaction ? 'transactions' : path;
  const [month, setMonth] = useState(currentMonth);
  const params = new URLSearchParams(query);
  const transactionMonth = params.get('month');
  const accountTab = params.get('tab');
  const [notice, setNotice] = useState('');
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const navigate = () => { setRouteKey(route()); window.scrollTo(0, 0); };
    window.addEventListener('hashchange', navigate);
    return () => window.removeEventListener('hashchange', navigate);
  }, []);
  useEffect(() => { document.title = pages[page][0] + ' · Smart Finance AI'; }, [page]);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(''), 4500);
    return () => clearTimeout(timer);
  }, [notice, version]);
  function changed(message) { setNotice(message); setVersion((value) => value + 1); }

  const Page = pages[page][2];
  const themeToggle = <button type="button" className="icon-button theme-toggle" aria-label={themeAction} title={themeAction}
    onClick={() => setTheme(dark ? 'light' : 'dark')}><ThemeIcon size={19} aria-hidden="true" /></button>;
  const extraPages = ['accounts'];
  function navLink([path, [name, Icon]], inMenu = false) {
    const extra = extraPages.includes(path);
    return <a key={path} href={'#' + path} className={extra && !inMenu ? 'nav-extra' : undefined}
      aria-current={page === path ? 'page' : undefined}
      onClick={inMenu ? (event) => { event.currentTarget.closest('details').open = false; } : undefined}>
      <Icon size={20} strokeWidth={1.8} aria-hidden="true" /><span>{name}</span>
    </a>;
  }
  return <div className={page === 'dashboard' ? 'shell dashboard-shell' : 'shell'}>
    <a className="skip" href="#main-content" onClick={(event) => { event.preventDefault(); document.getElementById('main-content').focus(); }}>Skip to content</a>
    <aside className="sidebar">
      <a href="#dashboard" className="brand"><span className="brand-mark"><ChartNoAxesCombined size={21} /></span><span>Smart Finance</span></a>
      <nav aria-label="Main navigation">
        {Object.entries(pages).filter(([path]) => path !== 'settings' && path !== 'chat').map((entry) => navLink(entry))}

        <details className="compact-nav">
          <summary className={extraPages.includes(page) ? 'nav-selected' : undefined}><MoreHorizontal size={17} aria-hidden="true" /> More</summary>
          <div>{extraPages.map((path) => navLink([path, pages[path]], true))}</div>
        </details>
      </nav>
      <div className="profile"><span className="avatar">MF</span><span>My Finance</span></div>
    </aside>
    <main id="main-content" tabIndex={-1}>
      <Suspense fallback={<LoadState state={{ loading: true }} />}><Page key={routeKey} version={version} changed={changed} newTransaction={newTransaction}
      month={month} setMonth={setMonth} accountTab={accountTab} transactionMonth={transactionMonth} themeToggle={themeToggle} theme={theme} setTheme={setTheme} /></Suspense></main>
    <a className="floating-ai-chat" href="#chat" aria-label="Open AI Chat" title="Open AI Chat" aria-current={page === 'chat' ? 'page' : undefined}>
      <MessageCircle size={22} aria-hidden="true" /><span>AI Chat</span>
    </a>
    {notice && <div className="toast" role="status"><CircleCheck size={19} />{notice}<button className="icon-button" aria-label="Dismiss notification" onClick={() => setNotice('')}><X size={16} /></button></div>}
  </div>;
}

createRoot(document.getElementById('root')).render(<App />);
