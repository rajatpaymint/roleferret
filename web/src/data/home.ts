/** data/home.json, the homepage's small daily summary written by pipeline/home.py. Kept apart from load.ts so
 * the landing page never pulls the full shards. A missing or malformed file resolves to null and the
 * landing page falls back to the manifest's totals. */
import { DATA_BASE } from './manifest';

export interface HomeCompany {
  /** display name */
  n: string;
  /** slug */
  k: string;
  dom: string | null;
  /** path under data/, e.g. "logos/acme.png" */
  logo: string | null;
  /** backers, top tier first (max 3) */
  b: string[];
  roles: number;
  in: number;
  rm: number;
}

/** A slim job record: id, title, company, location, remote, url, first seen. */
export interface HomeJob {
  i: string;
  t: string;
  c: string;
  l: string;
  r: 0 | 1;
  u: string;
  d: string;
}

export interface Home {
  generated_at: string;
  totals: { jobs: number; india: number; remote: number; vc_board: number; companies: number };
  tabs: [string, string][];
  places: [string, string][];
  companies: HomeCompany[];
  jobs: HomeJob[];
  /** "<tab>|<place>" -> indexes into jobs */
  picks: Record<string, number[]>;
  /** "<tab>|<place>" -> all matching jobs today */
  counts: Record<string, number>;
  cats: Record<string, number>;
}

let homeP: Promise<Home | null> | null = null;

const isPairs = (v: unknown) => Array.isArray(v) && v.every((p) => Array.isArray(p) && typeof p[0] === 'string' && typeof p[1] === 'string');

export function loadHome(): Promise<Home | null> {
  homeP ??= fetch(DATA_BASE + 'home.json', { cache: 'no-cache' })
    .then((r) => (r.ok ? r.json() : null))
    .then((h: Home | null) => {
      if (!h || typeof h !== 'object' || !h.totals || !isPairs(h.tabs) || !isPairs(h.places)) return null;
      if (!Array.isArray(h.companies) || !Array.isArray(h.jobs) || !h.picks || !h.counts) return null;
      h.companies = h.companies.filter((c) => c && typeof c.n === 'string' && typeof c.k === 'string');
      h.jobs = h.jobs.map((j) => (j && typeof j.t === 'string' ? j : { i: '', t: '', c: '', l: '', r: 0, u: '', d: '' }));
      h.cats ||= {};
      return h;
    })
    .catch(() => null);
  return homeP;
}

/** A logo path from home.json as a URL under data/, or null when it isn't a plain relative logos/ path. */
export function logoUrl(path: string | null): string | null {
  return path && /^logos\/[a-z0-9-]+\.(png|svg|ico|jpg|webp|gif)$/.test(path) ? DATA_BASE + path : null;
}

/** "today", "yesterday", "3d ago", "2w ago" from a YYYY-MM-DD first-seen date. */
export function ageLabel(d: string): string {
  const t = Date.parse(d + 'T00:00:00');
  if (isNaN(t)) return '';
  const days = Math.max(0, Math.floor((Date.now() - t) / 86_400_000));
  if (days === 0) return 'today';
  if (days === 1) return 'yesterday';
  if (days < 14) return `${days}d ago`;
  return `${Math.floor(days / 7)}w ago`;
}
