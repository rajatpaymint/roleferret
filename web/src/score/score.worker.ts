/// <reference lib="webworker" />
/**
 * Scoring worker. Message in: {req, profile, shards, data?}. `shards` lists the shard keys to score
 * (`<generated_at>:<shard>`); `data` carries the records of shards the worker does not hold yet. Shards are
 * cached here with their prepared text, so toggling a shard or editing the profile never re-sends or
 * re-prepares records the worker already has. Message out: {req, results, ms}, where results is
 * [{i, score, family, reason}] best first, or {req, error} when scoring failed.
 */
import type { JobRecord } from '../data/types';
import type { Profile } from '../profile/types';
import { scoreAll, type ScoreResult } from './scorer';

export interface ScoreRequest {
  req: number;
  profile: Profile;
  shards: string[];
  data?: Record<string, JobRecord[]>;
}

export interface ScoreResponse {
  req: number;
  results?: ScoreResult[];
  ms?: number;
  error?: string;
}

declare const self: DedicatedWorkerGlobalScope;
const shardCache = new Map<string, JobRecord[]>();
let combinedKey = '';
const runOf = (key: string) => key.slice(0, key.lastIndexOf(':'));
let combined: JobRecord[] = [];

/** The records of the requested shards, de-duplicated by id (the same array for the same shard list). */
function recordsFor(keys: string[]): JobRecord[] {
  const key = keys.join('|');
  if (key === combinedKey) return combined;
  const seen = new Set<string>();
  const out: JobRecord[] = [];
  for (const k of keys) {
    const part = shardCache.get(k);
    if (!part) throw new Error(`shard ${k} is missing in the worker`);
    for (const r of part) if (!seen.has(r.i)) (seen.add(r.i), out.push(r));
  }
  combinedKey = key;
  combined = out;
  return out;
}

self.onmessage = (e: MessageEvent<ScoreRequest>) => {
  const req = e.data?.req ?? -1;
  try {
    const { profile, shards, data } = e.data;
    if (data) {
      for (const [k, recs] of Object.entries(data)) if (Array.isArray(recs)) shardCache.set(k, recs);
      combinedKey = '';
    }
    // Keep only shards from the data runs still in use (the client mirrors this).
    const runs = new Set(shards.map(runOf));
    for (const k of shardCache.keys()) if (!runs.has(runOf(k))) shardCache.delete(k);
    const t0 = performance.now();
    const results = scoreAll(recordsFor(shards), profile);
    const msg: ScoreResponse = { req, results, ms: Math.round(performance.now() - t0) };
    self.postMessage(msg);
  } catch (err) {
    const msg: ScoreResponse = { req, error: err instanceof Error ? err.message : String(err) };
    self.postMessage(msg);
  }
};
