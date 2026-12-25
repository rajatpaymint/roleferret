/// <reference lib="webworker" />
/**
 * Scoring worker. Message in: {profile, records?, req?}. Records are cached between messages, so the
 * wizard's live preview can resend only the profile. Message out: {req, results, ms}, where results is
 * [{i, score, family, reason}] best first (non-matching and excluded jobs are left out).
 */
import type { JobRecord } from '../data/types';
import type { Profile } from '../profile/types';
import { scoreAll, type ScoreResult } from './scorer';

export interface ScoreRequest {
  profile: Profile;
  records?: JobRecord[];
  req?: number;
}

export interface ScoreResponse {
  req?: number;
  results: ScoreResult[];
  ms: number;
}

declare const self: DedicatedWorkerGlobalScope;
let cached: JobRecord[] = [];

self.onmessage = (e: MessageEvent<ScoreRequest>) => {
  const { profile, records, req } = e.data;
  if (records) cached = records;
  const t0 = performance.now();
  const results = scoreAll(cached, profile);
  const msg: ScoreResponse = { req, results, ms: Math.round(performance.now() - t0) };
  self.postMessage(msg);
};
