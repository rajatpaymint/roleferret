/**
 * Data loading: the manifest (always fresh) and the region shards a profile needs. Parsed shards are cached
 * in IndexedDB keyed by the manifest's generated_at, so a repeat visit on the same day skips the download.
 */
import { clear, createStore, del, get, set, type UseStore } from 'idb-keyval';
import type { Profile } from '../profile/types';
import type { JobRecord, Manifest } from './types';

type Shard = 'india' | 'remote';
const BASE = 'data/';

let idb: UseStore | null = null;
function cacheStore(): UseStore | null {
  try {
    return (idb ??= createStore('rf-cache', 'shards'));
  } catch {
    return null; // IndexedDB unavailable (private mode in some browsers)
  }
}

let manifestP: Promise<Manifest> | null = null;

export function loadManifest(): Promise<Manifest> {
  manifestP ??= fetch(BASE + 'manifest.json', { cache: 'no-cache' })
    .then((r) => {
      if (!r.ok) throw new Error(`manifest: HTTP ${r.status}`);
      return r.json() as Promise<Manifest>;
    })
    .catch((e) => {
      manifestP = null; // allow a retry
      throw e;
    });
  return manifestP;
}

/** Shards for a profile: India unless the visitor only wants global remote; remote when any remote toggle is on. */
export function shardsFor(p: Pick<Profile, 'globalRemote' | 'remoteIndia' | 'cities'> | null): Shard[] {
  if (!p) return ['india', 'remote'];
  const globalOnly = p.globalRemote && !p.remoteIndia && !p.cities.length;
  const out: Shard[] = [];
  if (!globalOnly) out.push('india');
  if (p.globalRemote || p.remoteIndia) out.push('remote');
  return out.length ? out : ['india'];
}

const shardP = new Map<string, Promise<JobRecord[]>>();

async function fetchShard(m: Manifest, name: Shard): Promise<JobRecord[]> {
  const info = m.shards[name];
  if (!info) return [];
  const key = `${m.generated_at}:${name}`;
  const store = cacheStore();
  if (store) {
    try {
      const hit = await get<JobRecord[]>(key, store);
      if (Array.isArray(hit)) return hit;
    } catch {
      /* cache unreadable: fall through to the network */
    }
  }
  const r = await fetch(BASE + info.file);
  if (!r.ok) throw new Error(`${info.file}: HTTP ${r.status}`);
  const recs = (await r.json()) as JobRecord[];
  if (store) {
    // Keep only the current day's copy of this shard.
    get<string>(`last:${name}`, store)
      .then((old) => (old && old !== key ? del(old, store) : undefined))
      .then(() => set(key, recs, store))
      .then(() => set(`last:${name}`, key, store))
      .catch(() => undefined);
  }
  return recs;
}

function shard(m: Manifest, name: Shard): Promise<JobRecord[]> {
  const key = `${m.generated_at}:${name}`;
  let p = shardP.get(key);
  if (!p) {
    p = fetchShard(m, name).catch((e) => {
      shardP.delete(key);
      throw e;
    });
    shardP.set(key, p);
  }
  return p;
}

const combined = new Map<string, JobRecord[]>();

export interface Loaded {
  manifest: Manifest;
  records: JobRecord[];
  /** YYYY-MM-DD of the data run; records with d === today are "new today" */
  today: string;
}

/** Records for the given shards. The same array object is returned for the same shard set and data run,
 * so the scoring worker only receives records when they actually change. */
export async function loadRecords(shards: Shard[]): Promise<Loaded> {
  const manifest = await loadManifest();
  const parts = await Promise.all(shards.map((s) => shard(manifest, s)));
  const key = manifest.generated_at + '|' + shards.join(',');
  let records = combined.get(key);
  if (!records) {
    const seen = new Set<string>();
    records = [];
    for (const part of parts) for (const r of part) if (!seen.has(r.i)) (seen.add(r.i), records.push(r));
    combined.clear();
    combined.set(key, records);
  }
  return { manifest, records, today: manifest.generated_at.slice(0, 10) };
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

/** Drop every cached shard (Settings → Reset). */
export async function clearDataCache(): Promise<void> {
  const store = cacheStore();
  if (store) await clear(store).catch(() => undefined);
  shardP.clear();
  combined.clear();
}
