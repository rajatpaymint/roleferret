/**
 * Data loading: the manifest (always fresh) and the region shards a profile needs. Parsed shards are cached
 * in IndexedDB keyed by the manifest's generated_at, so a repeat visit on the same day skips the download.
 * A shard that fails to download falls back to the last cached copy, and the other shards still load.
 */
import { clear, createStore, del, get, set, type UseStore } from 'idb-keyval';
import type { Profile } from '../profile/types';
import { DATA_BASE as BASE, loadManifest } from './manifest';
import type { JobRecord, Manifest } from './types';

export { loadManifest, updatedLabel, vocabOutdated } from './manifest';

export type Shard = 'india' | 'remote';

let idb: UseStore | null = null;
function cacheStore(): UseStore | null {
  try {
    return (idb ??= createStore('rf-cache', 'shards'));
  } catch {
    return null; // IndexedDB unavailable (private mode in some browsers)
  }
}

/** Shards for a profile: India unless the visitor only wants global remote; remote when any remote toggle is on;
 * both for "anywhere". */
export function shardsFor(p: Pick<Profile, 'globalRemote' | 'remoteIndia' | 'cities' | 'anywhere'> | null): Shard[] {
  if (!p || p.anywhere) return ['india', 'remote'];
  const globalOnly = p.globalRemote && !p.remoteIndia && !p.cities.length;
  const out: Shard[] = [];
  if (!globalOnly) out.push('india');
  if (p.globalRemote || p.remoteIndia) out.push('remote');
  return out.length ? out : ['india'];
}

/** One loaded shard. `key` is `<generated_at>:<shard>` of the data it holds; `stale` is set (to that
 * generated_at) when it is an older cached copy because today's download failed. */
export interface ShardData {
  name: Shard;
  key: string;
  records: JobRecord[];
  stale?: string;
}

/** Drop malformed entries and fill the fields the UI and scorer rely on. */
function cleanRecords(raw: unknown): JobRecord[] | null {
  if (!Array.isArray(raw)) return null;
  const out: JobRecord[] = [];
  for (const r of raw as JobRecord[]) {
    if (!r || typeof r !== 'object' || typeof r.i !== 'string' || typeof r.t !== 'string') continue;
    if (typeof r.c !== 'string') r.c = '';
    if (typeof r.l !== 'string') r.l = '';
    if (!Array.isArray(r.f)) r.f = [];
    out.push(r);
  }
  return out;
}

async function cachedFallback(name: Shard, store: UseStore | null): Promise<ShardData | null> {
  if (!store) return null;
  try {
    const key = await get<string>(`last:${name}`, store);
    if (typeof key !== 'string') return null;
    const recs = cleanRecords(await get(key, store));
    if (!recs) return null;
    return { name, key, records: recs, stale: key.slice(0, key.lastIndexOf(':')) };
  } catch {
    return null;
  }
}

async function fetchShard(m: Manifest, name: Shard): Promise<ShardData> {
  const info = m.shards?.[name];
  const key = `${m.generated_at}:${name}`;
  if (!info) return { name, key, records: [] };
  const store = cacheStore();
  if (store) {
    try {
      const hit = await get(key, store);
      if (Array.isArray(hit)) return { name, key, records: hit as JobRecord[] };
    } catch {
      /* cache unreadable: fall through to the network */
    }
  }
  let recs: JobRecord[] | null;
  try {
    // The query string busts any CDN or browser copy of an older run (the file name stays the same).
    const r = await fetch(`${BASE}${info.file}?v=${encodeURIComponent(m.generated_at)}`);
    if (!r.ok) throw new Error(`${info.file}: HTTP ${r.status}`);
    recs = cleanRecords(await r.json());
    if (!recs) throw new Error(`${info.file}: not a list of jobs`);
  } catch (e) {
    const old = await cachedFallback(name, store);
    if (old) return old;
    throw e;
  }
  if (store) {
    const fresh = recs;
    // Keep only the current day's copy of this shard.
    get<string>(`last:${name}`, store)
      .then((old) => (old && old !== key ? del(old, store) : undefined))
      .then(() => set(key, fresh, store))
      .then(() => set(`last:${name}`, key, store))
      .catch(() => undefined);
  }
  return { name, key, records: recs };
}

const shardP = new Map<string, Promise<ShardData>>();

function shard(m: Manifest, name: Shard): Promise<ShardData> {
  const key = `${m.generated_at}:${name}`;
  let p = shardP.get(key);
  if (!p) {
    p = fetchShard(m, name).then(
      (d) => {
        if (d.stale) shardP.delete(key); // try today's copy again next time
        return d;
      },
      (e) => {
        shardP.delete(key);
        throw e;
      },
    );
    shardP.set(key, p);
  }
  return p;
}

const combined = new Map<string, JobRecord[]>();

export interface Loaded {
  manifest: Manifest;
  /** the shards that loaded, for the scoring worker */
  parts: ShardData[];
  /** all their records, de-duplicated */
  records: JobRecord[];
  /** YYYY-MM-DD of the data run; records with d === today are "new today" */
  today: string;
  /** human-readable notes about stale or missing shards */
  notes: string[];
}

function dateLabel(iso: string): string {
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

const SHARD_LABEL: Record<Shard, string> = { india: 'India', remote: 'remote' };

/** Records for the given shards. Shards load independently: a failed one falls back to its last cached
 * copy or is left out with a note; only when none loads does this reject. */
export async function loadRecords(shards: Shard[]): Promise<Loaded> {
  const manifest = await loadManifest();
  const settled = await Promise.allSettled(shards.map((s) => shard(manifest, s)));
  const parts: ShardData[] = [];
  const notes: string[] = [];
  let firstError: unknown = null;
  settled.forEach((r, k) => {
    if (r.status === 'fulfilled') {
      parts.push(r.value);
      if (r.value.stale) notes.push(`Showing ${SHARD_LABEL[r.value.name]} jobs from ${dateLabel(r.value.stale)}; today's list didn't load.`);
    } else {
      firstError ??= r.reason;
      notes.push(`Couldn't load the ${SHARD_LABEL[shards[k]]} jobs.`);
    }
  });
  if (!parts.length) throw firstError instanceof Error ? firstError : new Error(String(firstError));
  const key = parts.map((p) => p.key).join('|');
  let records = combined.get(key);
  if (!records) {
    const seen = new Set<string>();
    records = [];
    for (const part of parts) for (const r of part.records) if (!seen.has(r.i)) (seen.add(r.i), records.push(r));
    combined.clear();
    combined.set(key, records);
  }
  return { manifest, parts, records, today: manifest.generated_at.slice(0, 10), notes };
}

/** Drop every cached shard (Settings → Reset). */
export async function clearDataCache(): Promise<void> {
  const store = cacheStore();
  if (store) await clear(store).catch(() => undefined);
  shardP.clear();
  combined.clear();
}
