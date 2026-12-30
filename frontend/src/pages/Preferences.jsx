import { CircleDollarSign, HardDrive, Moon, Sun, UserRound } from 'lucide-react';
import { api } from '../api';
import { LoadState, PageTitle, useLoad } from '../ui';

export function Preferences({ theme, setTheme }) {
  const state = useLoad((signal) => api('/profile', { signal }), []);
  return <>
    <PageTitle title="Settings" />
    <section className="panel appearance" aria-labelledby="appearance-title">
      <div><h2 id="appearance-title">Appearance</h2><p className="muted">Choose a theme for all pages.</p></div>
      <fieldset className="segmented theme-options">
        <legend className="visually-hidden">Theme</legend>
        {[['light', 'Light', Sun], ['dark', 'Dark', Moon]].map(([value, label, Icon]) =>
          <label key={value}>
            <input type="radio" name="theme" value={value} checked={theme === value} onChange={() => setTheme(value)} />
            <span><Icon size={16} aria-hidden="true" /> {label}</span>
          </label>
        )}
      </fieldset>
    </section>
    {state.data ? <div className="account-grid">
      <section className="panel account-card"><span className="metric-icon transfer"><UserRound size={18} /></span><h2>Profile</h2><p className="account-value">{state.data.display_name}</p><p className="muted">{state.data.time_zone}</p></section>
      <section className="panel account-card"><span className="metric-icon income"><CircleDollarSign size={18} /></span><h2>Currency</h2><p className="account-value">{state.data.currency_code}</p><p className="muted">Indian rupee (₹)</p></section>
      <section className="panel account-card"><span className="metric-icon transfer"><HardDrive size={18} /></span><h2>Application</h2><p className="account-value">Smart Finance AI</p><p className="muted">Version 0.5.0 · Local SQLite storage</p></section>
    </div> : <LoadState state={state} />}
  </>;
}
