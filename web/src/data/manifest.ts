/** data/manifest.json, always revalidated. Kept apart from load.ts so the landing page stays light. */
import type { Manifest } from './types';

export const DATA_BASE = 'data/';
let manifestP: Promise<Manifest> | null = null;
let fetchedAt = 0;

/** The manifest; `maxAgeMs` re-fetches it when the copy in memory is older than that. */
export function loadManifest(maxAgeMs = Infinity): Promise<Manifest> {
  if (manifestP && Date.now() - fetchedAt > maxAgeMs) manifestP = null;
  manifestP ??= fetch(DATA_BASE + 'manifest.json', { cache: 'no-cache' })
    .then((r) => {
      if (!r.ok) throw new Error(`manifest: HTTP ${r.status}`);
      return r.json() as Promise<Manifest>;
    })
    .then((m) => {
      if (!m || typeof m.generated_at !== 'string' || !m.shards || typeof m.shards !== 'object') throw new Error('manifest: unexpected format');
      fetchedAt = Date.now();
      return m;
    })
    .catch((e) => {
      manifestP = null; // allow a retry
      throw e;
    });
  return manifestP;
}

/** True when the data was built with a different vocabulary than this copy of the app (a newer deploy). */
export function vocabOutdated(m: Manifest): boolean {
  return !!m.vocab_hash && m.vocab_hash !== __VOCAB_HASH__;
}

/** "Updated 8:02 AM today" / "Updated 8:02 AM, 24 Dec" in the visitor's time zone. */
export function updatedLabel(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '';
  const time = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  const now = new Date();
  const yest = new Date(now);
  yest.setDate(now.getDate() - 1);
  if (d.toDateString() === now.toDateString()) return `Updated ${time} today`;
  if (d.toDateString() === yest.toDateString()) return `Updated ${time} yesterday`;
  return `Updated ${time}, ${d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}`;
}
