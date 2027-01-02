import { useState } from 'preact/hooks';
import type { Route } from '../router';
import { applyTheme, loadTheme, nextTheme, type Theme } from '../theme';
import { useProfile } from '../profile/storage';
import { REPO_URL } from './Footer';

const TABS: [Route, string][] = [
  ['/inbox', 'Inbox'],
  ['/shortlist', 'Shortlist'],
  ['/tracker', 'Tracker'],
  ['/settings', 'Settings'],
];

const THEME_ICON: Record<Theme, string> = { system: '◐', dark: '☾', light: '☀' };

export function Nav({ route }: { route: Route }) {
  const [theme, setTheme] = useState<Theme>(loadTheme);
  const profile = useProfile();
  const cycle = () => {
    const t = nextTheme(theme);
    applyTheme(t);
    setTheme(t);
  };
  return (
    <nav class="top">
      <div class="nav-in">
        <a class="brand" href="#/" aria-label="RoleFerret home">
          <img class="brand-logo" src="./logo.svg" alt="" width="28" height="28" />
          RoleFerret
        </a>
        {TABS.map(([r, label]) => (
          <a key={r} href={'#' + r} class={'tab' + (route === r ? ' on' : '')} aria-current={route === r ? 'page' : undefined}>
            {label}
          </a>
        ))}
        <div class="nav-end">
          <a class="tab gh-link" href={REPO_URL} target="_blank" rel="noopener noreferrer" title="RoleFerret on GitHub">
            ★ GitHub
          </a>
          <button class="ghost icon" onClick={cycle} title={`Theme: ${theme} (click to change)`} aria-label={`Theme: ${theme}`}>
            {THEME_ICON[theme]}
          </button>
          <a
            class={'btn primary pref-cta' + (profile ? '' : ' pulse') + (route === (profile ? '/setup' : '/resume') ? ' on' : '')}
            href={profile ? '#/setup' : '#/resume'}
            title={profile ? 'Change the roles, levels, cities and sectors you want' : 'Upload your resume and get matching jobs'}
          >
            <span aria-hidden="true">{profile ? '🎯' : '📄'}</span>
            <span class="full">{profile ? 'Edit role preferences' : 'Upload resume'}</span>
            <span class="short">{profile ? 'Preferences' : 'Resume'}</span>
          </a>
        </div>
      </div>
    </nav>
  );
}
