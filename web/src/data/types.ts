/** One compact job record as published by pipeline/features.py `extract` (or written by RoleFerret Mail). */
export interface JobRecord {
  /** stable id: sha1(canonical url)[:12] */
  i: string;
  /** title */
  t: string;
  /** company */
  c: string;
  /** location text ("A · B · C" when merged) */
  l: string;
  /** remote flag */
  r: 0 | 1;
  /** posting url */
  u: string;
  /** source: v = VC portfolio board, c = company board, e = the visitor's own alert email (RoleFerret Mail) */
  s: 'v' | 'c' | 'e';
  /** "via <fund>" for VC-board jobs; the sender (linkedin, iimjobs, wellfound) for email jobs */
  v: string | null;
  /** region shard: in = India, rm = remote */
  g: 'in' | 'rm';
  /** ids of shared/vocab.json terms found in title + description */
  f: number[];
  /** snippet, <= 160 chars */
  x: string;
  /** first seen, YYYY-MM-DD */
  d: string;
}

export interface ShardInfo {
  file: string;
  count: number;
  bytes: number;
}

/** data/manifest.json as written by pipeline/publish.py */
export interface Manifest {
  generated_at: string;
  version: string;
  vocab_hash: string;
  shards: Record<'india' | 'remote', ShardInfo>;
  totals: { jobs: number; india: number; remote: number; vc_board: number };
}
