/** The profile lives in localStorage `rf.profile`. Components subscribe with useProfile(). */
import { useEffect, useState } from 'preact/hooks';
import { FAMILY_INFO, SECTOR_IDS } from './library';
import { LEVELS, PROFILE_VERSION, type Profile } from './types';

const KEY = 'rf.profile';
type Listener = (p: Profile | null) => void;
const listeners = new Set<Listener>();
let current: Profile | null | undefined;

function strings(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string').map((s) => s.trim()).filter(Boolean) : [];
}

const FAMILY_IDS = new Set(FAMILY_INFO.map((f) => f.id));
const SECTORS = new Set(SECTOR_IDS);

/** Renamed family ids: old id -> current id. Empty until a family is renamed. */
const FAMILY_ALIASES: Record<string, string> = {};

/** A current family id for a stored one, or null when it is unknown. */
function familyId(id: string): string | null {
  const cur = Object.prototype.hasOwnProperty.call(FAMILY_ALIASES, id) ? FAMILY_ALIASES[id] : id;
  return FAMILY_IDS.has(cur) ? cur : null;
}

/** Coerce anything (stored JSON, an imported backup) into a valid Profile, or null. */
export function sanitizeProfile(raw: unknown): Profile | null {
  if (!raw || typeof raw !== 'object') return null;
  const o = raw as Record<string, unknown>;
  const families: string[] = [];
  for (const raw of strings(o.families)) {
    const id = familyId(raw);
    if (id && !families.includes(id)) families.push(id);
  }
  families.splice(5);
  if (!families.length) return null; // nothing usable left: the visitor goes through the wizard again
  const overrides: Record<string, string[]> = {};
  if (o.titleTermOverrides && typeof o.titleTermOverrides === 'object' && !Array.isArray(o.titleTermOverrides)) {
    for (const [k, v] of Object.entries(o.titleTermOverrides as Record<string, unknown>)) {
      const id = familyId(k);
      const terms = strings(v);
      if (id && terms.length) overrides[id] = terms;
    }
  }
  const n = Number(o.indiaFirst);
  return {
    v: PROFILE_VERSION,
    families,
    titleTermOverrides: overrides,
    seniority: strings(o.seniority).filter((l): l is Profile['seniority'][number] => (LEVELS as string[]).includes(l)),
    cities: strings(o.cities),
    remoteIndia: !!o.remoteIndia,
    remoteOnly: !!o.remoteOnly,
    globalRemote: !!o.globalRemote,
    relocate: !!o.relocate,
    anywhere: !!o.anywhere,
    indiaFirst: Number.isFinite(n) ? Math.min(1, Math.max(0, n)) : 1,
    sectors: strings(o.sectors).filter((x) => SECTORS.has(x)),
    neverTitles: strings(o.neverTitles),
    neverCompanies: strings(o.neverCompanies),
    leadershipOnly: !!o.leadershipOnly,
    skills: strings(o.skills).slice(0, 300),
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

// Another tab saved or cleared the profile: pick it up here too.
if (typeof window !== 'undefined') {
  window.addEventListener('storage', (e) => {
    if (e.key !== KEY && e.key !== null) return; // null: the other tab cleared all storage
    let next: Profile | null = null;
    try {
      next = e.newValue ? sanitizeProfile(JSON.parse(e.newValue)) : null;
    } catch {
      next = null;
    }
    current = next;
    listeners.forEach((l) => l(next));
  });
}
