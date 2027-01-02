import { Footer } from './components/Footer';
import { Nav } from './components/Nav';
import { lazyPage } from './lazy';
import About from './pages/About';
import Landing from './pages/Landing';
import { useLocation, type Route } from './router';

const Wizard = lazyPage(() => import('./pages/Wizard'));
const Inbox = lazyPage(() => import('./pages/Inbox'));
const Shortlist = lazyPage(() => import('./pages/Shortlist'));
const Tracker = lazyPage(() => import('./pages/Tracker'));
const Settings = lazyPage(() => import('./pages/Settings'));
const Resume = lazyPage(() => import('./pages/Resume'));

function Backdrop() {
  return (
    <div class="backdrop" aria-hidden="true">
      <div class="blob b1" /><div class="blob b2" /><div class="blob b3" /><div class="floor" />
    </div>
  );
}

const PAGES: Record<Route, preact.FunctionComponent> = {
  '/': Landing,
  '/setup': Wizard,
  '/inbox': Inbox,
  '/shortlist': Shortlist,
  '/tracker': Tracker,
  '/settings': Settings,
  '/about': About,
  '/resume': Resume,
};

export function App() {
  const { route, params } = useLocation();
  const Page = PAGES[route];
  return (
    <>
      <Backdrop />
      <Nav route={route} />
      <main>
        <Page key={route + '?' + params.toString()} />
      </main>
      <Footer />
    </>
  );
}
