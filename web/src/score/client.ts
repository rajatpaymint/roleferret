/** Promise wrapper around the scoring worker; only the newest request's reply resolves. */
import type { JobRecord } from '../data/types';
import type { Profile } from '../profile/types';
import type { ScoreRequest, ScoreResponse } from './score.worker';

let worker: Worker | null = null;
let seq = 0;
const pending = new Map<number, (r: ScoreResponse) => void>();

function getWorker(): Worker {
  if (!worker) {
    worker = new Worker(new URL('./score.worker.ts', import.meta.url), { type: 'module' });
    worker.onmessage = (e: MessageEvent<ScoreResponse>) => {
      const req = e.data.req ?? -1;
      const done = pending.get(req);
      pending.delete(req);
      // Superseded requests are dropped (their promises stay pending and are garbage collected).
      if (done && req === seq) done(e.data);
    };
  }
  return worker;
}

/** Score in the worker. Pass records the first time (or when they change); later calls may omit them. */
export function scoreInWorker(profile: Profile, records?: JobRecord[]): Promise<ScoreResponse> {
  const req = ++seq;
  const msg: ScoreRequest = { profile, records, req };
  return new Promise((resolve) => {
    pending.set(req, resolve);
    getWorker().postMessage(msg);
  });
}
