/**
 * Per-job local state in IndexedDB (idb-keyval): status, history, follow-up date, notes and a snapshot of
 * the compact record, so shortlisted and tracked jobs stay visible after they leave the daily data.
 * The whole map is held in memory and written through on every change.
 */
import { createStore, del, get, set, type UseStore } from 'idb-keyval';
import { useEffect, useState } from 'preact/hooks';
import type { JobRecord } from '../data/types';

export const STATUSES = ['new', 'shortlisted', 'applied', 'interviewing', 'offer', 'rejected', 'hidden'] as const;
export type Status = (typeof STATUSES)[number];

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
}

export type JobMap = Record<string, JobState>;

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
let readyP: Promise<void> | null = null;
const listeners = new Set<() => void>();
let writeQ: Promise<unknown> = Promise.resolve();

function emit() {
  listeners.forEach((l) => l());
}

function persist() {
  const s = store();
  if (!s) return;
  const snapshot = jobs;
  writeQ = writeQ.then(() => set(KEY, snapshot, s)).catch(() => undefined);
}

export function initStore(): Promise<void> {
  readyP ??= (async () => {
    const s = store();
    if (s) {
      try {
        const v = await get<JobMap>(KEY, s);
        if (v && typeof v === 'object') jobs = v;
      } catch {
        /* unreadable: start empty for this session */
      }
    }
    ready = true;
    emit();
  })();
  return readyP;
}

export function getJobs(): JobMap {
  return jobs;
}

/** The job map, re-rendering on change. `ready` is false until IndexedDB has been read. */
export function useJobs(): { jobs: JobMap; ready: boolean } {
  const [, tick] = useState(0);
  useEffect(() => {
    const l = () => tick((n) => n + 1);
    listeners.add(l);
    initStore();
    return () => void listeners.delete(l);
  }, []);
  return { jobs, ready };
}

export interface StatusContext {
  rec?: JobRecord;
  score?: number;
  family?: string;
  reason?: string;
}

/** Set a job's status. Returns the previous state, for undo. Moving back to "new" with no notes or
 * follow-up drops the entry entirely. */
export function setStatus(id: string, status: Status, ctx: StatusContext = {}): JobState | undefined {
  const prev = jobs[id];
  const at = new Date().toISOString();
  const next: JobState = { ...(prev || { history: [] }), status, history: [...(prev?.history || []), { s: status, at }] };
  if (status !== 'hidden' && status !== 'new') {
    if (ctx.rec) next.snapshot = ctx.rec;
    if (ctx.score !== undefined) next.score = ctx.score;
    if (ctx.family) next.family = ctx.family;
    if (ctx.reason) next.reason = ctx.reason;
  }
  if (status === 'hidden') delete next.snapshot;
  const copy = { ...jobs };
  if (status === 'new' && !next.notes && !next.followUp) delete copy[id];
  else copy[id] = next;
  jobs = copy;
  persist();
  emit();
  return prev;
}

/** Put back a previous state (undo). */
export function restoreJob(id: string, prev: JobState | undefined): void {
  const copy = { ...jobs };
  if (prev) copy[id] = prev;
  else delete copy[id];
  jobs = copy;
  persist();
  emit();
}

export function updateJob(id: string, patch: Partial<Pick<JobState, 'followUp' | 'notes'>>): void {
  const cur = jobs[id];
  if (!cur) return;
  jobs = { ...jobs, [id]: { ...cur, ...patch } };
  persist();
  emit();
}

function validState(v: unknown): v is JobState {
  if (!v || typeof v !== 'object') return false;
  const o = v as JobState;
  return (STATUSES as readonly string[]).includes(o.status) && Array.isArray(o.history);
}

/** Replace everything (import). Invalid entries are skipped; returns how many were kept. */
export async function replaceJobs(next: unknown): Promise<number> {
  const clean: JobMap = {};
  if (next && typeof next === 'object') {
    for (const [id, v] of Object.entries(next as Record<string, unknown>)) {
      if (!validState(v)) continue;
      const snap = v.snapshot;
      if (snap && (typeof snap !== 'object' || typeof snap.t !== 'string' || typeof snap.c !== 'string')) delete v.snapshot;
      clean[id] = v;
    }
  }
  await initStore();
  jobs = clean;
  persist();
  await writeQ;
  emit();
  return Object.keys(clean).length;
}

export async function clearJobs(): Promise<void> {
  await initStore();
  jobs = {};
  const s = store();
  if (s) writeQ = writeQ.then(() => del(KEY, s)).catch(() => undefined);
  await writeQ;
  emit();
}
