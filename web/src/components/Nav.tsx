import { useState } from 'preact/hooks';
import type { Route } from '../router';
import { applyTheme, loadTheme, nextTheme, type Theme } from '../theme';

const TABS: [Route, string][] = [
  ['/inbox', 'Inbox'],
  ['/shortlist', 'Shortlist'],
  ['/tracker', 'Tracker'],
  ['/settings', 'Settings'],
];

const THEME_ICON: Record<Theme, string> = { system: '◐', dark: '☾', light: '☀' };

export function Nav({ route }: { route: Route }) {
  const [theme, setTheme] = useState<Theme>(loadTheme);
  const cycle = () => {
    const t = nextTheme(theme);
    applyTheme(t);
    setTheme(t);
  };
  return (
    <nav class="top">
      <div class="nav-in">
        <a class="brand" href="#/" aria-label="RoleFerret home">
          <span class="cube" aria-hidden="true"><i /><i /><i /><i /><i /><i /></span>
          RoleFerret
        </a>
        {TABS.map(([r, label]) => (
          <a key={r} href={'#' + r} class={'tab' + (route === r ? ' on' : '')} aria-current={route === r ? 'page' : undefined}>
            {label}
          </a>
        ))}
        <div class="nav-end">
          <button class="ghost icon" onClick={cycle} title={`Theme: ${theme} (click to change)`} aria-label={`Theme: ${theme}`}>
            {THEME_ICON[theme]}
          </button>
          <a class="btn primary" href="#/setup">Set up</a>
        </div>
      </div>
    </nav>
  );
}
