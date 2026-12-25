/** Text normalisation and term matching shared by the scorer (ported from the portal's scorer.py). */

const SPACED_DASH_RE = /\s+[-–—]+\s+|[–—]/g;
const SEP_RE = /[,/&()|:;_[\]]+/g;
const WS_RE = /\s+/g;

/** Lowercase and turn separators into spaces ("Director - Product (Payments/Fintech)" ->
 * "director product payments fintech"). In-word hyphens, dots, plus signs and apostrophes stay
 * ("co-founder", "node.js", "c++", "founder's office"). */
export function tnorm(text: string): string {
  return (text || '').toLowerCase().replace(SPACED_DASH_RE, ' ').replace(SEP_RE, ' ').replace(WS_RE, ' ').trim();
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Word-bounded (not a letter or digit on either side), case-insensitive on lowercase text, with an
 * optional plural s: the same rule pipeline/features.py uses for vocabulary terms. */
export function termRe(normTerm: string): RegExp {
  return new RegExp('(?<![a-z0-9])' + escapeRe(normTerm) + 's?(?![a-z0-9])');
}

interface Term {
  orig: string;
  norm: string;
  rx: RegExp;
}

/** A list of terms matched against already-normalised text. A single combined regex answers "any
 * hit?"; only on a hit are the terms checked one by one (with `includes` as a cheap prefilter), which
 * keeps scoring tens of thousands of titles fast. */
export class Matcher {
  private readonly terms: Term[];
  private readonly anyRe: RegExp | null;

  constructor(terms: readonly string[], normalise: (s: string) => string = tnorm) {
    const seen = new Set<string>();
    this.terms = [];
    for (const orig of terms) {
      const norm = normalise(orig || '');
      if (!norm || seen.has(norm)) continue;
      seen.add(norm);
      this.terms.push({ orig, norm, rx: termRe(norm) });
    }
    // One alternation over all terms (longest first) answers "any hit?" in a single native regex pass;
    // same semantics as testing each term, since the engine tries every alternative at every position.
    const alts = this.terms.map((t) => escapeRe(t.norm)).sort((a, b) => b.length - a.length);
    this.anyRe = alts.length ? new RegExp('(?<![a-z0-9])(?:' + alts.join('|') + ')s?(?![a-z0-9])') : null;
  }

  get size(): number {
    return this.terms.length;
  }

  /** Original spellings of the terms found in text. */
  hits(text: string): string[] {
    const out: string[] = [];
    if (!this.any(text)) return out;
    for (const t of this.terms) if (text.includes(t.norm) && t.rx.test(text)) out.push(t.orig);
    return out;
  }

  count(text: string): number {
    let n = 0;
    if (!this.any(text)) return n;
    for (const t of this.terms) if (text.includes(t.norm) && t.rx.test(text)) n++;
    return n;
  }

  any(text: string): boolean {
    return this.anyRe !== null && this.anyRe.test(text);
  }
}

/** Legal-form and filler words dropped from company names, so "Acme Technologies Pvt. Ltd." ==
 * "ACME" == "Acme Inc". Same list as the portal's company_key. */
const COMPANY_NOISE = new Set(
  ('pvt private ltd limited inc incorporated corp corporation llp llc gmbh plc co company technologies ' +
    'technology labs solutions software india the').split(' '),
);

/** Canonical company key for "never show" matching: lowercase, & -> and, no punctuation, noise words
 * dropped, no spaces. Falls back to the plain compacted name when only noise words remain. */
export function companyKey(name: string): string {
  const words = (name || '').toLowerCase().replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, ' ').trim().split(' ').filter(Boolean);
  return words.filter((w) => !COMPANY_NOISE.has(w)).join('') || words.join('');
}
