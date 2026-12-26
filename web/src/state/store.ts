/**
 * Per-job local state in IndexedDB (idb-keyval): status, history, follow-up date, notes and a snapshot of
 * the compact record, so shortlisted and tracked jobs stay visible after they leave the daily data.
 * The whole map is held in memory. Each change is written as a read-modify-write of just that job (so two
 * open tabs don't overwrite each other's changes), and other tabs are told to reload over a
 * BroadcastChannel. When the saved state can't be read, nothing is written for the rest of the session, so
 * a passing IndexedDB hiccup can never wipe it.
 */
import { createStore, del, get, set, update, type UseStore } from 'idb-keyval';
import { useEffect, useState } from 'preact/hooks';
import { sanitizeDraft, sanitizeSmart, type Draft, type Smart } from '../ai/types';
import type { JobRecord } from '../data/types';
import { migrateSmart } from './smart';

export const STATUSES = ['new', 'shortlisted', 'applied', 'interviewing', 'offer', 'rejected', 'hidden'] as const;
export type Status = (typeof STATUSES)[number];

/** Statuses of jobs the visitor has applied to; hiding one keeps its snapshot. */
export const TRACKED: readonly Status[] = ['applied', 'interviewing', 'offer', 'rejected'];

export interface JobState {
  status: Status;
  history: { s: Status; at: string }[];
  /** YYYY-MM-DD */
  followUp?: string;
  notes?: string;
  snapshot?: JobRecord;
  /** score, family id and reason when the status was set */
  score?: number;
  family?: string;
  reason?: string;
  /** "Title · Company" of a hidden job whose snapshot was dropped */
  label?: string;
  /** AI-drafted resume and cover letter (after the truth check) */
  draft?: Draft;
  // Smart-check results live in state/smart.ts, not here.
}

export type JobMap = Record<string, JobState>;

export const READ_FAILED = "Couldn't load your saved jobs; changes won't be saved this session.";
export const WRITE_FAILED = "Couldn't save your latest change in this browser's storage.";

const KEY = 'jobs';
let idb: UseStore | null = null;
function store(): UseStore | null {
  try {
    return (idb ??= createStore('rf-state', 'kv'));
  } catch {
    return null;
  }
}

let jobs: JobMap = {};
let ready = false;
let readOnly = false;
let notice: string | null = null;
let writeNoticeShown = false;
let readyP: Promise<void> | null = null;
const listeners = new Set<() => void>();
let writeQ: Promise<unknown> = Promise.resolve();

function emit() {
  listeners.forEach((l) => l());
}

function showNotice(text: string) {
  notice = text;
  emit();
}

export function dismissNotice(): void {
  notice = null;
  emit();
}

// ---- cross-tab sync ----

let channel: BroadcastChannel | null = null;
function bc(): BroadcastChannel | null {
  if (channel || typeof BroadcastChannel === 'undefined') return channel;
  try {
    channel = new BroadcastChannel('rf-state');
    channel.onmessage = () => void reloadFromDisk();
  } catch {
    channel = null;
  }
  return channel;
}

/** Another tab wrote: re-read the saved map (unless this session is read-only). */
async function reloadFromDisk() {
  const s = store();
  if (!s || readOnly || !ready) return;
  try {
    await writeQ; // our own pending writes land first
    jobs = sanitizeJobs(await get(KEY, s));
    emit();
  } catch {
    /* keep what we have */
  }
}

function announce() {
  try {
    bc()?.postMessage('changed');
  } catch {
    /* channel closed */
  }
}

// ---- writes ----

function queue(write: (s: UseStore) => Promise<unknown>) {
  const s = store();
  if (!s || readOnly) return;
  writeQ = writeQ
    .then(() => write(s))
    .then(announce, () => {
      if (writeNoticeShown) return;
      writeNoticeShown = true;
      showNotice(WRITE_FAILED);
    });
}

/** Write some jobs (or their removal) into the saved map, leaving every other job as it is on disk. */
function persistJob(...ids: string[]) {
  const values = ids.map((id) => [id, jobs[id]] as const);
  queue((s) =>
    update<JobMap>(
      KEY,
      (cur) => {
        const next: JobMap = cur && typeof cur === 'object' ? { ...cur } : {};
        for (const [id, value] of values) {
          if (value) next[id] = value;
          else delete next[id];
        }
        return next;
      },
      s,
    ),
  );
}

// ---- reads ----

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function initStore(): Promise<void> {
  readyP ??= (async () => {
    const s = store();
    let loaded = false;
    if (s) {
      for (let attempt = 0; attempt < 2 && !loaded; attempt++) {
        if (attempt) await wait(400); // retry once
        try {
          const raw = await get(KEY, s);
          jobs = sanitizeJobs(raw);
          loaded = true;
          await moveLegacySmart(raw);
        } catch {
          /* retry, then give up */
        }
      }
    }
    if (!loaded) {
      readOnly = true;
      notice = READ_FAILED;
    }
    bc();
    ready = true;
    emit();
  })();
  return readyP;
}

export function getJobs(): JobMap {
  return jobs;
}

/** The job map, re-rendering on change. `ready` is false until IndexedDB has been read; `notice` is a
 * storage problem to show the visitor once. */
export function useJobs(): { jobs: JobMap; ready: boolean; notice: string | null } {
  const [, tick] = useState(0);
  useEffect(() => {
    const l = () => tick((n) => n + 1);
    listeners.add(l);
    initStore();
    return () => void listeners.delete(l);
  }, []);
  return { jobs, ready, notice };
}

export interface StatusContext {
  rec?: JobRecord;
  score?: number;
  family?: string;
  reason?: string;
}

function labelOf(rec: JobRecord | undefined): string | undefined {
  return rec ? [rec.t, rec.c].filter(Boolean).join(' · ') || undefined : undefined;
}

/** Set a job's status. Returns the previous state, for undo. Moving back to "new" with no notes or
 * follow-up drops the entry entirely. Hiding drops the snapshot unless the job was applied to. */
export function setStatus(id: string, status: Status, ctx: StatusContext = {}): JobState | undefined {
  const prev = jobs[id];
  const at = new Date().toISOString();
  const next: JobState = { ...(prev || { history: [] }), status, history: [...(prev?.history || []), { s: status, at }] };
  if (status !== 'hidden' && status !== 'new') {
    if (ctx.rec) next.snapshot = ctx.rec;
    if (ctx.score !== undefined) next.score = ctx.score;
    if (ctx.family) next.family = ctx.family;
    if (ctx.reason) next.reason = ctx.reason;
    delete next.label;
  }
  if (status === 'hidden') {
    next.label = labelOf(ctx.rec || prev?.snapshot) || prev?.label;
    if (!prev || !TRACKED.includes(prev.status)) delete next.snapshot;
  }
  const copy = { ...jobs };
  if (status === 'new' && !next.notes && !next.followUp && !next.draft) delete copy[id];
  else copy[id] = next;
  jobs = copy;
  persistJob(id);
  emit();
  return prev;
}

/** Unhide: back to the tracked status it had before hiding, otherwise back to the inbox. */
export function unhide(id: string): void {
  const cur = jobs[id];
  if (!cur || cur.status !== 'hidden') return;
  const before = [...cur.history].reverse().find((h) => h.s !== 'hidden')?.s;
  setStatus(id, before && TRACKED.includes(before) && cur.snapshot ? before : 'new');
}

/** Put back a previous state (undo). */
export function restoreJob(id: string, prev: JobState | undefined): void {
  const copy = { ...jobs };
  if (prev) copy[id] = prev;
  else delete copy[id];
  jobs = copy;
  persistJob(id);
  emit();
}

export function updateJob(id: string, patch: Partial<Pick<JobState, 'followUp' | 'notes'>>): void {
  const cur = jobs[id];
  if (!cur) return;
  jobs = { ...jobs, [id]: { ...cur, ...patch } };
  persistJob(id);
  emit();
}

/** Save a draft on a saved job. */
export function setDraft(id: string, draft: Draft): void {
  const cur = jobs[id];
  if (!cur) return;
  jobs = { ...jobs, [id]: { ...cur, draft } };
  persistJob(id);
  emit();
}

/** True for an entry that carries nothing worth keeping in job state (an old smart-check-only entry). */
const isEmptyNew = (st: JobState) => st.status === 'new' && !st.notes && !st.followUp && !st.draft;

/**
 * Older versions kept smart-check results in job state, adding "new" entries just to hold them. Move those
 * results to the smart store, then drop the field and the smart-only entries from the saved map. Failures
 * leave the old data in place (sanitizeJobs already ignores it in memory).
 */
async function moveLegacySmart(raw: unknown): Promise<void> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return;
  const legacy: [string, Smart][] = [];
  for (const [id, v] of Object.entries(raw as Record<string, unknown>)) {
    const smart = v && typeof v === 'object' ? sanitizeSmart((v as { smart?: unknown }).smart) : null;
    if (smart && !BAD_KEYS.has(id)) legacy.push([id, smart]);
  }
  if (!legacy.length) return;
  try {
    await migrateSmart(legacy);
    // sanitizeJobs drops the field and the entries that only held it.
    queue((st) => update<JobMap>(KEY, (cur) => sanitizeJobs(cur), st));
  } catch {
    /* try again next load */
  }
}

// ---- validation (stored state and imported backups) ----

const BAD_KEYS = new Set(['__proto__', 'constructor', 'prototype']);
const isStatus = (v: unknown): v is Status => typeof v === 'string' && (STATUSES as readonly string[]).includes(v);

function str(v: unknown): string | undefined {
  if (typeof v === 'string') return v;
  if (typeof v === 'number' && Number.isFinite(v)) return String(v);
  if (typeof v === 'boolean') return String(v);
  return undefined;
}

function cleanSnapshot(v: unknown, id: string): JobRecord | undefined {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return undefined;
  const o = v as Record<string, unknown>;
  const t = str(o.t);
  const c = str(o.c);
  if (t === undefined || c === undefined) return undefined;
  return {
    i: str(o.i) ?? id,
    t,
    c,
    l: str(o.l) ?? '',
    r: o.r === 1 || o.r === true ? 1 : 0,
    u: str(o.u) ?? '',
    s: o.s === 'v' || o.s === 'e' ? o.s : 'c',
    v: str(o.v) ?? null,
    g: o.g === 'rm' ? 'rm' : 'in',
    f: Array.isArray(o.f) ? o.f.filter((n): n is number => typeof n === 'number' && Number.isInteger(n) && n >= 0) : [],
    x: str(o.x) ?? '',
    d: str(o.d) ?? '',
  };
}

function cleanState(v: unknown, id: string): JobState | null {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return null;
  const o = v as Record<string, unknown>;
  if (!isStatus(o.status)) return null;
  const history = Array.isArray(o.history)
    ? o.history
        .filter((h): h is { s: Status; at: string } => !!h && typeof h === 'object' && isStatus(h.s) && typeof h.at === 'string')
        .map((h) => ({ s: h.s, at: h.at }))
    : [];
  const out: JobState = { status: o.status, history };
  const score = typeof o.score === 'number' ? o.score : typeof o.score === 'string' ? Number(o.score) : NaN;
  if (Number.isFinite(score)) out.score = Math.max(0, Math.min(100, score));
  for (const k of ['family', 'reason', 'notes', 'followUp', 'label'] as const) {
    const s = str(o[k]);
    if (s) out[k] = s;
  }
  const snap = cleanSnapshot(o.snapshot, id);
  if (snap) out.snapshot = snap;
  const draft = sanitizeDraft(o.draft);
  if (draft) out.draft = draft;
  return out;
}

/** Coerce anything (the stored map, an imported backup's jobState) into a valid JobMap. */
export function sanitizeJobs(raw: unknown): JobMap {
  const clean: JobMap = {};
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return clean;
  for (const [id, v] of Object.entries(raw as Record<string, unknown>)) {
    if (!id || BAD_KEYS.has(id)) continue;
    const s = cleanState(v, id);
    if (s && !isEmptyNew(s)) clean[id] = s;
  }
  return clean;
}

/** Replace everything (import). Invalid entries are skipped; returns how many were kept. Rejects when the
 * new state could not be saved. */
export async function replaceJobs(next: unknown): Promise<number> {
  const clean = sanitizeJobs(next);
  await initStore();
  const s = store();
  if (!s) throw new Error("This browser's storage isn't available.");
  await writeQ;
  await set(KEY, clean, s);
  readOnly = false; // what's on disk now matches what's in memory
  jobs = clean;
  announce();
  emit();
  return Object.keys(clean).length;
}

export async function clearJobs(): Promise<void> {
  await initStore();
  jobs = {};
  const s = store();
  if (s) {
    await writeQ;
    await del(KEY, s).catch(() => undefined);
    readOnly = false;
    announce();
  }
  if (notice === READ_FAILED) notice = null;
  emit();
}
