import { useEffect, useState } from 'preact/hooks';

/** Hash routes. Hash routing works on GitHub Pages without server rewrites. */
export const ROUTES = ['/', '/setup', '/inbox', '/shortlist', '/tracker', '/settings', '/about', '/resume'] as const;
export type Route = (typeof ROUTES)[number];

export interface Location {
  route: Route;
  /** Query parameters after the route, e.g. #/inbox?min=70 */
  params: URLSearchParams;
}

export function parseHash(hash: string): Location {
  const raw = hash.replace(/^#/, '') || '/';
  const [path, query = ''] = raw.split('?', 2);
  const clean = ('/' + path.replace(/^\/+|\/+$/g, '')) as Route;
  return { route: (ROUTES as readonly string[]).includes(clean) ? clean : '/', params: new URLSearchParams(query) };
}

export function href(route: Route, params?: Record<string, string | number | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) if (v !== undefined && v !== '') q.set(k, String(v));
  const qs = q.toString();
  return '#' + route + (qs ? '?' + qs : '');
}

export function navigate(route: Route, params?: Record<string, string | number | undefined>): void {
  const next = href(route, params);
  if (window.location.hash !== next) window.location.hash = next;
}

export function useLocation(): Location {
  const [loc, setLoc] = useState(() => parseHash(window.location.hash));
  useEffect(() => {
    const on = () => {
      setLoc(parseHash(window.location.hash));
      window.scrollTo(0, 0);
    };
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return loc;
}
