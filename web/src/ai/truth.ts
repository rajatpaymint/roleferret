/** The truth check's filter: remove every bullet and sentence the check model flagged as unsupported. */
import type { Draft } from './types';

/** Flags shorter than this (after normalising) are ignored, so a stray "a" can't wipe the draft. */
const MIN_FLAG = 6;
/** A unit matches a flag when it holds at least this share of the flag's words. */
const OVERLAP = 0.8;
/** A unit wholly inside a longer flag is removed only when it is at least this share of the flag's words. */
const CONTAINED = 0.6;

/** Lowercase, drop apostrophes, turn punctuation and parentheses into spaces, collapse whitespace. */
export function normalize(text: string): string {
  return text
    .toLowerCase()
    .replace(/['‘’`]/g, '')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim();
}

function splitSentences(text: string): string[] {
  return text.split(/(?<=[.!?])\s+(?=\S)/);
}

interface Flag {
  raw: string;
  n: string;
  tokens: Set<string>;
  hit: boolean;
}

const tokensOf = (n: string) => new Set(n.split(' ').filter(Boolean));
const padded = (n: string) => ` ${n} `;

/** True when `unit` (a bullet, sentence or tagline) is what `flag` points at. */
function matches(flag: Flag, unit: string): boolean {
  const n = normalize(unit);
  if (!n) return false;
  if (padded(n).includes(padded(flag.n))) return true;
  const ut = tokensOf(n);
  if (padded(flag.n).includes(padded(n))) return ut.size >= CONTAINED * flag.tokens.size;
  let shared = 0;
  for (const t of flag.tokens) if (ut.has(t)) shared++;
  return shared >= OVERLAP * flag.tokens.size;
}

/**
 * Returns a copy of `draft` without any bullet, tagline or sentence a flag matches (see `matches`), the list
 * of what was removed, and the flags that matched nothing (`unmatched`), which the caller must show the
 * visitor rather than treat as "nothing unsupported". Sections and cover paragraphs left empty are dropped.
 * Untouched paragraphs keep their exact text.
 */
export function applyTruthCheck(
  draft: Draft,
  unsupported: readonly string[],
): { draft: Draft; removed: string[]; unmatched: string[] } {
  const seen = new Set<string>();
  const flags: Flag[] = [];
  for (const raw of unsupported) {
    if (typeof raw !== 'string') continue;
    const n = normalize(raw);
    if (n.length < MIN_FLAG || seen.has(n)) continue;
    seen.add(n);
    flags.push({ raw: raw.trim(), n, tokens: tokensOf(n), hit: false });
  }
  const removed: string[] = [];
  const flagged = (text: string) => {
    let any = false;
    for (const f of flags) {
      if (matches(f, text)) {
        f.hit = true;
        any = true;
      }
    }
    return any;
  };
  const prose = (text: string): string => {
    if (!flags.length || !text) return text;
    const parts = splitSentences(text);
    const drop = parts.map((p) => flagged(p));
    // A flag that spans several sentences: drop the sentences that together make it up.
    const block = padded(normalize(text));
    for (const f of flags) {
      if (f.hit || !block.includes(padded(f.n))) continue;
      parts.forEach((p, i) => {
        const n = normalize(p);
        if (n && padded(f.n).includes(padded(n))) {
          drop[i] = true;
          f.hit = true;
        }
      });
    }
    if (!drop.some(Boolean)) return text;
    parts.forEach((p, i) => drop[i] && removed.push(p.trim()));
    return parts
      .filter((_, i) => !drop[i])
      .join(' ')
      .trim();
  };

  const r = draft.resume;
  let tagline = r.tagline;
  if (tagline && flags.length && flagged(tagline)) {
    removed.push(tagline);
    tagline = '';
  }
  const summary = prose(r.summary);
  const sections = r.sections
    .map((sec) => ({
      heading: sec.heading,
      bullets: sec.bullets.filter((b) => {
        if (!flagged(b)) return true;
        removed.push(b);
        return false;
      }),
    }))
    .filter((sec) => sec.bullets.length > 0);
  const paragraphs = draft.cover.paragraphs.map(prose).filter((p) => p.trim());

  const resume = { ...r, tagline, summary, sections };
  const unmatched = flags.filter((f) => !f.hit).map((f) => f.raw);
  return { draft: { ...draft, resume, cover: { paragraphs } }, removed, unmatched };
}
