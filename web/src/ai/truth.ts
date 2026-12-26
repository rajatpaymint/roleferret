/** The truth check's filter: remove every bullet and sentence the check model flagged as unsupported. */
import type { Draft } from './types';

/** Flags shorter than this (after normalising) are ignored, so a stray "a" can't wipe the draft. */
const MIN_FLAG = 6;

function norm(text: string): string {
  return text
    .toLowerCase()
    .replace(/[‘’]/g, "'")
    .replace(/[“”]/g, '"')
    .replace(/[–—]/g, '-')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/^[-•*\s]+/, '')
    .replace(/[.!?;,:\s]+$/, '');
}

function splitSentences(text: string): string[] {
  return text.split(/(?<=[.!?])\s+(?=\S)/);
}

/**
 * Returns a copy of `draft` without any bullet, tagline or sentence that contains (or is contained in) one
 * of the `unsupported` strings, plus the list of what was removed. Sections left empty are dropped, and so
 * are cover-letter paragraphs left empty. Untouched paragraphs keep their exact text.
 */
export function applyTruthCheck(draft: Draft, unsupported: readonly string[]): { draft: Draft; removed: string[] } {
  const flags = [...new Set(unsupported.filter((u) => typeof u === 'string').map(norm))].filter((f) => f.length >= MIN_FLAG);
  const removed: string[] = [];
  const flagged = (text: string) => {
    const n = norm(text);
    return !!n && flags.some((f) => n.includes(f) || (n.length >= MIN_FLAG && f.includes(n)));
  };
  const prose = (text: string): string => {
    if (!flags.length) return text;
    const parts = splitSentences(text);
    const kept = parts.filter((p) => {
      if (!flagged(p)) return true;
      removed.push(p.trim());
      return false;
    });
    return kept.length === parts.length ? text : kept.join(' ').trim();
  };

  const r = draft.resume;
  let tagline = r.tagline;
  if (tagline && flagged(tagline)) {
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
  return { draft: { ...draft, resume, cover: { paragraphs } }, removed };
}
