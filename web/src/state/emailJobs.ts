/**
 * Jobs from the visitor's own alert emails, imported from a file written by RoleFerret Mail (mail/ in the
 * repo). Kept in IndexedDB key `rf.emailJobs` as a map id → compact record (s = "e"). Imports merge with
 * what is there; records whose email date is more than 30 days old are dropped. They are part of backups.
 * In the Inbox they join the daily data, except where the daily data already has the same job (same id,
 * or same company + title), in which case the daily copy wins.
 */
import { createStore, del, get, set, type UseStore } from 'idb-keyval';
import { useEffect, useState } from 'preact/hooks';
import type { JobRecord } from '../data/types';

export const EMAIL_KEY = 'rf.emailJobs';
export const EMAIL_APP = 'roleferret-mail';
export const EMAIL_FORMAT = 1;
export const MAX_AGE_DAYS = 30;
export const MAX_RECORDS = 5000;
export const VOCAB_NOTE = 'These email jobs were made with a different RoleFerret version; skill matching limited.';
export const SENDERS = ['linkedin', 'iimjobs', 'wellfound'] as const;

export type EmailMap = Record<string, JobRecord>;

const BAD_KEYS = new Set(['__proto__', 'constructor', 'prototype']);
const ID_RE = /^[0-9a-f]{12}$/;
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const MAX_TEXT = 300;

const isStr = (v: unknown, max = MAX_TEXT): v is string => typeof v === 'string' && v.length <= max;

/** YYYY-MM-DD of `days` days before `now` (local). */
export function cutoffDate(now: Date = new Date(), days = MAX_AGE_DAYS): string {
  const d = new Date(now);
  d.setDate(d.getDate() - days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** One record, strictly: right types, a 12-hex id, an http(s) URL, a known sender, a real date. Null when
 * anything is off. `keepFeatures` false empties `f` (the file used another vocabulary). */
export function cleanEmailRecord(v: unknown, keepFeatures = true): JobRecord | null {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return null;
  const o = v as Record<string, unknown>;
  if (!isStr(o.i) || !ID_RE.test(o.i)) return null;
  if (!isStr(o.t) || !o.t.trim() || !isStr(o.c) || !o.c.trim() || !isStr(o.l)) return null;
  if (o.r !== 0 && o.r !== 1) return null;
  if (!isStr(o.u, 2000) || !/^https?:\/\/[^\s]+$/i.test(o.u)) return null;
  if (o.s !== 'e') return null;
  if (typeof o.v !== 'string' || !(SENDERS as readonly string[]).includes(o.v)) return null;
  if (o.g !== 'in' && o.g !== 'rm') return null;
  if (!Array.isArray(o.f) || o.f.length > 500 || !o.f.every((n) => typeof n === 'number' && Number.isInteger(n) && n >= 0)) return null;
  if (!isStr(o.x)) return null;
  if (!isStr(o.d) || !DATE_RE.test(o.d) || isNaN(Date.parse(o.d))) return null;
  return {
    i: o.i,
    t: o.t.trim(),
    c: o.c.trim(),
    l: o.l.trim(),
    r: o.r,
    u: o.u.trim(),
    s: 'e',
    v: o.v,
    g: o.g,
    f: keepFeatures ? [...(o.f as number[])] : [],
    x: o.x,
    d: o.d,
  };
}

export interface ParsedEmailFile {
  records: JobRecord[];
  /** records that failed validation */
  skipped: number;
  /** the file's vocab_hash differs from this build's: f was emptied */
  vocabMismatch: boolean;
}

/** Validate a RoleFerret Mail file. Throws (with a message for the visitor) when it isn't one. */
export function parseEmailFile(data: unknown, vocabHash: string): ParsedEmailFile {
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('This is not a RoleFerret Mail file.');
  const o = data as Record<string, unknown>;
  if (o.app !== EMAIL_APP) throw new Error('This is not a RoleFerret Mail file (made by roleferret-mail fetch).');
  if (o.format !== EMAIL_FORMAT)
    throw new Error(`This file uses format ${JSON.stringify(o.format ?? null)}, which this version can't read (it reads format ${EMAIL_FORMAT}).`);
  if (!Array.isArray(o.jobs)) throw new Error('This file has no job list.');
  if (o.jobs.length > MAX_RECORDS) throw new Error(`This file has more than ${MAX_RECORDS} jobs.`);
  const vocabMismatch = typeof o.vocab_hash !== 'string' || o.vocab_hash !== vocabHash;
  const records: JobRecord[] = [];
  let skipped = 0;
  for (const raw of o.jobs) {
    const r = cleanEmailRecord(raw, !vocabMismatch);
    if (r) records.push(r);
    else skipped++;
  }
  return { records, skipped, vocabMismatch };
}

/** Coerce a stored or backed-up map into a valid EmailMap, dropping records older than the cutoff. */
export function sanitizeEmailJobs(raw: unknown, cutoff: string = cutoffDate()): EmailMap {
  const out: EmailMap = {};
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out;
  for (const [id, v] of Object.entries(raw as Record<string, unknown>)) {
    if (BAD_KEYS.has(id)) continue;
    const r = cleanEmailRecord(v);
    if (r && r.i === id && r.d >= cutoff) out[id] = r;
  }
  return out;
}

/** Merge new records into a map (a newer email date wins for the same id) and drop old ones. */
export function mergeEmailJobs(cur: EmailMap, add: JobRecord[], cutoff: string = cutoffDate()): EmailMap {
  const next: EmailMap = {};
  for (const [id, r] of Object.entries(cur)) if (r.d >= cutoff) next[id] = r;
  for (const r of add) {
    if (r.d < cutoff) continue;
    const old = next[r.i];
    if (!old || r.d >= old.d) next[r.i] = r;
  }
  return next;
}

/** Company + title, lowercased with punctuation collapsed, for spotting the same job from two sources. */
export function jobKey(r: Pick<JobRecord, 'c' | 't'>): string {
  const n = (s: string) => (s || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  return n(r.c) + '|' + n(r.t);
}

/** Email records not already in the daily data (by id, or by company + title). */
export function emailOnly(email: EmailMap, daily: readonly JobRecord[]): JobRecord[] {
  const ids = new Set<string>();
  const keys = new Set<string>();
  for (const r of daily) {
    ids.add(r.i);
    keys.add(jobKey(r));
  }
  return Object.values(email)
    .filter((r) => !ids.has(r.i) && !keys.has(jobKey(r)))
    .sort((a, b) => b.d.localeCompare(a.d) || a.i.localeCompare(b.i));
}

// ---- storage ----

let idb: UseStore | null = null;
function store(): UseStore | null {
  try {
    return (idb ??= createStore('rf-state', 'kv'));
  } catch {
    return null;
  }
}

let map: EmailMap = {};
/** bumps on every change, so the Inbox can key its scoring cache */
let version = 0;
let loadP: Promise<void> | null = null;
let writeQ: Promise<unknown> = Promise.resolve();
const listeners = new Set<() => void>();
const emit = () => {
  version++;
  listeners.forEach((l) => l());
};

export function initEmailJobs(): Promise<void> {
  loadP ??= (async () => {
    const s = store();
    if (!s) return;
    try {
      const raw = await get(EMAIL_KEY, s);
      map = sanitizeEmailJobs(raw);
      // Persist the pruning of old records.
      if (raw && Object.keys(map).length !== Object.keys(raw as object).length) await save(map);
    } catch {
      /* unreadable: show none */
    }
    emit();
  })();
  return loadP;
}

function save(next: EmailMap): Promise<void> {
  const s = store();
  if (!s) return Promise.reject(new Error("This browser's storage isn't available."));
  const p = writeQ.then(() => (Object.keys(next).length ? set(EMAIL_KEY, next, s) : del(EMAIL_KEY, s)));
  writeQ = p.catch(() => undefined);
  return p;
}

export function getEmailJobs(): EmailMap {
  return map;
}

/** The email-job map and a version number that changes with it. */
export function useEmailJobs(): { email: EmailMap; version: number } {
  const [, tick] = useState(0);
  useEffect(() => {
    const l = () => tick((n) => n + 1);
    listeners.add(l);
    initEmailJobs();
    return () => void listeners.delete(l);
  }, []);
  return { email: map, version };
}

/** Merge imported records in and save. Returns how many are new and the total kept. */
export async function importEmailJobs(records: JobRecord[]): Promise<{ added: number; total: number }> {
  await initEmailJobs();
  const next = mergeEmailJobs(map, records);
  const added = Object.keys(next).filter((id) => !map[id]).length;
  await save(next);
  map = next;
  emit();
  return { added, total: Object.keys(next).length };
}

/** Replace everything (backup import). Returns how many were kept. */
export async function replaceEmailJobs(raw: unknown): Promise<number> {
  await initEmailJobs();
  const next = sanitizeEmailJobs(raw);
  await save(next);
  map = next;
  emit();
  return Object.keys(next).length;
}

export async function clearEmailJobs(): Promise<void> {
  await initEmailJobs();
  await save({}).catch(() => undefined);
  map = {};
  emit();
}
