/**
 * Smart-check results, kept apart from job state in IndexedDB key `rf.smart`: job id → note, adjustment,
 * a hash of the profile document they were made from, and the date. Entries made from another profile
 * document are ignored and dropped, and entries for jobs no longer in today's data are pruned. They are not
 * part of backups.
 */
import { createStore, del, get, update, type UseStore } from 'idb-keyval';
import { useEffect, useMemo, useState } from 'preact/hooks';
import { getProfileDoc, useAi } from '../ai/config';
import { sanitizeSmart, type Smart } from '../ai/types';

export const SMART_KEY = 'rf.smart';

export interface SmartEntry {
  smart: Smart;
  /** profileHash() of the profile document used */
  hash: string;
  /** YYYY-MM-DD (local) */
  date: string;
}

type SmartMap = Record<string, SmartEntry>;

/** Short FNV-1a hash of the profile document. */
export function profileHash(doc: string = getProfileDoc()): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < doc.length; i++) {
    h ^= doc.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return (h >>> 0).toString(16);
}

function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

let idb: UseStore | null = null;
function store(): UseStore | null {
  try {
    return (idb ??= createStore('rf-state', 'kv'));
  } catch {
    return null;
  }
}

let map: SmartMap = {};
let loadP: Promise<void> | null = null;
let writeQ: Promise<unknown> = Promise.resolve();
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

const BAD_KEYS = new Set(['__proto__', 'constructor', 'prototype']);

function sanitize(raw: unknown): SmartMap {
  const out: SmartMap = {};
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out;
  for (const [id, v] of Object.entries(raw as Record<string, unknown>)) {
    if (!id || BAD_KEYS.has(id) || !v || typeof v !== 'object') continue;
    const o = v as Record<string, unknown>;
    const smart = sanitizeSmart(o.smart);
    if (smart && typeof o.hash === 'string' && typeof o.date === 'string') out[id] = { smart, hash: o.hash, date: o.date };
  }
  return out;
}

/** Apply a change to the saved map (read-modify-write, so other tabs' entries survive) and to memory. */
function change(fn: (m: SmartMap) => SmartMap): Promise<void> {
  map = fn({ ...map });
  emit();
  const s = store();
  if (!s) return Promise.reject(new Error('storage unavailable'));
  const p = writeQ.then(() => update<SmartMap>(SMART_KEY, (cur) => fn(sanitize(cur)), s));
  writeQ = p.catch(() => undefined);
  return p;
}

export function initSmart(): Promise<void> {
  loadP ??= (async () => {
    const s = store();
    if (!s) return;
    try {
      const saved = sanitize(await get(SMART_KEY, s));
      map = { ...saved, ...map };
    } catch {
      /* keep what we have */
    }
    emit();
    pruneSmart(); // the profile document may have changed since they were saved
  })();
  return loadP;
}

/** Save smart-check results made from the current profile document. */
export function setSmart(entries: [string, Smart][]): void {
  if (!entries.length) return;
  const hash = profileHash();
  const date = today();
  change((m) => {
    for (const [id, smart] of entries) m[id] = { smart, hash, date };
    return m;
  }).catch(() => undefined);
}

/** Drop entries made from another profile document, and (when given) entries for ids not in `keep`. */
export function pruneSmart(keep?: ReadonlySet<string>): void {
  const hash = profileHash();
  const stale = (id: string, e: SmartEntry) => e.hash !== hash || (!!keep && !keep.has(id));
  if (!Object.entries(map).some(([id, e]) => stale(id, e))) return;
  change((m) => {
    for (const [id, e] of Object.entries(m)) if (stale(id, e)) delete m[id];
    return m;
  }).catch(() => undefined);
}

/** Move smart results found in old job state here (made from the current profile document). Entries that
 * already exist win. Resolves once they are saved. */
export async function migrateSmart(entries: [string, Smart][]): Promise<void> {
  if (!entries.length) return;
  await initSmart();
  const hash = profileHash();
  const date = today();
  await change((m) => {
    for (const [id, smart] of entries) m[id] ??= { smart, hash, date };
    return m;
  });
}

export async function clearSmart(): Promise<void> {
  map = {};
  emit();
  const s = store();
  if (s) {
    await writeQ;
    await del(SMART_KEY, s).catch(() => undefined);
  }
}

/** Smart results for the current profile document, by job id; re-renders on change. Entries from an older
 * profile document are cleared as soon as it changes. */
export function useSmart(): Record<string, Smart> {
  const [, tick] = useState(0);
  useAi(); // re-render when the profile document changes
  const hash = profileHash();
  useEffect(() => {
    const l = () => tick((n) => n + 1);
    listeners.add(l);
    initSmart();
    return () => void listeners.delete(l);
  }, []);
  useEffect(() => pruneSmart(), [hash]);
  return useMemo(() => {
    const out: Record<string, Smart> = {};
    for (const [id, e] of Object.entries(map)) if (e.hash === hash) out[id] = e.smart;
    return out;
  }, [map, hash]); // `map` is replaced on every change
}
