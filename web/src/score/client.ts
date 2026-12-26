/** Promise wrapper around the scoring worker; only the newest request settles. The worker module is
 * created on first use, so it never weighs on the main bundle or the first paint. Every failure (an error
 * reply, a worker crash, an unreadable message) rejects, so a caller never waits forever. */
import type { JobRecord } from '../data/types';
import type { Profile } from '../profile/types';
import type { ScoreRequest, ScoreResponse } from './score.worker';

/** One shard's records, keyed `<generated_at>:<shard>`. */
export interface ShardPart {
  key: string;
  records: JobRecord[];
}

export interface Scored {
  results: NonNullable<ScoreResponse['results']>;
  ms: number;
}

interface Pending {
  resolve: (r: Scored) => void;
  reject: (e: Error) => void;
}

let worker: Worker | null = null;
let seq = 0;
/** shard keys the current worker already holds */
const held = new Set<string>();
const pending = new Map<number, Pending>();

const runOf = (key: string) => key.slice(0, key.lastIndexOf(':'));

function failAll(err: Error) {
  const latest = pending.get(seq);
  pending.clear();
  latest?.reject(err);
}

function reset(err: Error) {
  worker?.terminate();
  worker = null;
  held.clear();
  failAll(err);
}

function getWorker(): Worker {
  if (!worker) {
    const w = new Worker(new URL('./score.worker.ts', import.meta.url), { type: 'module' });
    w.onmessage = (e: MessageEvent<ScoreResponse>) => {
      const req = e.data?.req ?? -1;
      const p = pending.get(req);
      // Superseded requests are dropped along with anything older.
      for (const k of pending.keys()) if (k <= req) pending.delete(k);
      if (!p || req !== seq) return;
      if (e.data.error || !e.data.results) p.reject(new Error(e.data.error || 'Scoring failed'));
      else p.resolve({ results: e.data.results, ms: e.data.ms ?? 0 });
    };
    w.onerror = (e: ErrorEvent) => {
      e.preventDefault();
      reset(new Error(e.message || 'The scoring worker crashed'));
    };
    w.onmessageerror = () => reset(new Error('The scoring worker sent an unreadable reply'));
    worker = w;
  }
  return worker;
}

/** Start the worker (module download and evaluation) ahead of the first score, e.g. while the job data
 * loads, so that cost overlaps the download instead of following it. */
export function warmScorer(): void {
  try {
    getWorker();
  } catch {
    /* scoreInWorker reports the failure */
  }
}

/** Score the given shards in the worker. Only shards the worker does not hold yet are posted. */
export function scoreInWorker(profile: Profile, parts: ShardPart[]): Promise<Scored> {
  const req = ++seq;
  return new Promise<Scored>((resolve, reject) => {
    try {
      const w = getWorker();
      let data: Record<string, JobRecord[]> | undefined;
      for (const part of parts) {
        if (held.has(part.key)) continue;
        (data ??= {})[part.key] = part.records;
        held.add(part.key);
      }
      // Mirror the worker's eviction: it keeps only the data runs named in this request.
      const runs = new Set(parts.map((p) => runOf(p.key)));
      for (const k of held) if (!runs.has(runOf(k))) held.delete(k);
      pending.set(req, { resolve, reject });
      const msg: ScoreRequest = { req, profile, shards: parts.map((p) => p.key), data };
      w.postMessage(msg);
    } catch (err) {
      pending.delete(req);
      reset(err instanceof Error ? err : new Error(String(err)));
      reject(err instanceof Error ? err : new Error(String(err)));
    }
  });
}
