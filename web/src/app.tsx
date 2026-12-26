import type { ComponentChildren } from 'preact';
import { Nav } from './components/Nav';
import { lazyPage } from './lazy';
import { useLocation, type Route } from './router';

const Wizard = lazyPage(() => import('./pages/Wizard'));
const Inbox = lazyPage(() => import('./pages/Inbox'));
const Shortlist = lazyPage(() => import('./pages/Shortlist'));
const Tracker = lazyPage(() => import('./pages/Tracker'));
const Settings = lazyPage(() => import('./pages/Settings'));

function Backdrop() {
  return (
    <div class="backdrop" aria-hidden="true">
      <div class="blob b1" /><div class="blob b2" /><div class="blob b3" /><div class="floor" />
    </div>
  );
}

function Placeholder({ title, children }: { title: string; children?: ComponentChildren }) {
  return (
    <section>
      <h2>{title}</h2>
      <div class="panel" style={{ marginTop: '18px' }}>
        {children || <p class="sub">Coming soon.</p>}
      </div>
    </section>
  );
}

function Landing() {
  return (
    <section>
      <div class="hero">
        <div class="txt">
          <h1>
            Every startup job in India, plus global remote, <span class="grad">ranked for you.</span>
          </h1>
          <p class="sub">Free and open source. No account; your settings stay in your browser.</p>
          <div class="hero-stats">
            <a class="btn primary" href="#/setup">Start</a>
            <a class="btn" href="#/about">How it works</a>
          </div>
        </div>
        <div class="orb lg" aria-hidden="true"><div class="ring" /></div>
      </div>
    </section>
  );
}

const PAGES: Record<Route, preact.FunctionComponent> = {
  '/': Landing,
  '/setup': Wizard,
  '/inbox': Inbox,
  '/shortlist': Shortlist,
  '/tracker': Tracker,
  '/settings': Settings,
  '/about': () => <Placeholder title="About" />,
};

export function App() {
  const { route } = useLocation();
  const Page = PAGES[route];
  return (
    <>
      <Backdrop />
      <Nav route={route} />
      <main>
        <Page />
      </main>
    </>
  );
}
