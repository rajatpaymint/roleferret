/** The profile lives in localStorage `rf.profile`. Components subscribe with useProfile(). */
import { useEffect, useState } from 'preact/hooks';
import { LEVELS, type Profile } from './types';

const KEY = 'rf.profile';
type Listener = (p: Profile | null) => void;
const listeners = new Set<Listener>();
let current: Profile | null | undefined;

function strings(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string').map((s) => s.trim()).filter(Boolean) : [];
}

/** Coerce anything (stored JSON, an imported backup) into a valid Profile, or null. */
export function sanitizeProfile(raw: unknown): Profile | null {
  if (!raw || typeof raw !== 'object') return null;
  const o = raw as Record<string, unknown>;
  const families = strings(o.families).slice(0, 5);
  if (!families.length) return null;
  const overrides: Record<string, string[]> = {};
  if (o.titleTermOverrides && typeof o.titleTermOverrides === 'object') {
    for (const [k, v] of Object.entries(o.titleTermOverrides as Record<string, unknown>)) {
      const terms = strings(v);
      if (terms.length) overrides[k] = terms;
    }
  }
  const n = Number(o.indiaFirst);
  return {
    families,
    titleTermOverrides: overrides,
    seniority: strings(o.seniority).filter((l): l is Profile['seniority'][number] => (LEVELS as string[]).includes(l)),
    cities: strings(o.cities),
    remoteIndia: !!o.remoteIndia,
    globalRemote: !!o.globalRemote,
    relocate: !!o.relocate,
    indiaFirst: Number.isFinite(n) ? Math.min(1, Math.max(0, n)) : 1,
    sectors: strings(o.sectors),
    neverTitles: strings(o.neverTitles),
    neverCompanies: strings(o.neverCompanies),
    leadershipOnly: !!o.leadershipOnly,
    createdAt: typeof o.createdAt === 'string' ? o.createdAt : new Date().toISOString(),
  };
}

export function loadProfile(): Profile | null {
  if (current !== undefined) return current;
  try {
    const raw = localStorage.getItem(KEY);
    current = raw ? sanitizeProfile(JSON.parse(raw)) : null;
  } catch {
    current = null;
  }
  return current;
}

export function saveProfile(p: Profile | null): void {
  current = p;
  try {
    if (p) localStorage.setItem(KEY, JSON.stringify(p));
    else localStorage.removeItem(KEY);
  } catch {
    /* storage blocked: the profile lasts for this page view */
  }
  listeners.forEach((l) => l(p));
}

export function useProfile(): Profile | null {
  const [p, setP] = useState<Profile | null>(loadProfile);
  useEffect(() => {
    listeners.add(setP);
    return () => void listeners.delete(setP);
  }, []);
  return p;
}
