/** Text normalisation and term matching shared by the scorer. */

/** One run of separators and whitespace: spaces, , / & ( ) | : ; _ [ ], en and em dashes, and hyphens
 * that stand between spaces (" - "). In-word hyphens are not separators. */
const SEP_RUN_RE = /(?:\s+[-\u2013\u2014]+(?=\s)|[\s,/&()|:;_[\]\u2013\u2014])+/g;

/** Lowercase and turn separators into spaces ("Director - Product (Payments/Fintech)" ->
 * "director product payments fintech"). In-word hyphens, dots, plus signs and apostrophes stay
 * ("co-founder", "node.js", "c++", "founder's office"). One lowercase and one replace pass. */
export function tnorm(text: string): string {
  if (typeof text !== 'string' || !text) return '';
  if (text.includes('\u2019')) text = text.replace(/\u2019/g, "'");
  return text.toLowerCase().replace(SEP_RUN_RE, ' ').trim();
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Terms shorter than this get no optional plural "s" ("mis" must not match "miss"). */
export const PLURAL_MIN_LEN = 4;

/** Word-bounded (not a letter or digit on either side), case-insensitive on lowercase text, with an
 * optional plural s for terms of PLURAL_MIN_LEN+ characters: the same rule pipeline/features.py uses
 * for vocabulary terms. */
export function termRe(normTerm: string): RegExp {
  const plural = normTerm.length >= PLURAL_MIN_LEN ? 's?' : '';
  return new RegExp('(?<![a-z0-9])' + escapeRe(normTerm) + plural + '(?![a-z0-9])');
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
    const alt = (ts: Term[]) => ts.map((t) => escapeRe(t.norm)).sort((a, b) => b.length - a.length).join('|');
    const long = this.terms.filter((t) => t.norm.length >= PLURAL_MIN_LEN);
    const short = this.terms.filter((t) => t.norm.length < PLURAL_MIN_LEN);
    const body = [long.length ? `(?:${alt(long)})s?` : '', short.length ? `(?:${alt(short)})` : ''].filter(Boolean).join('|');
    this.anyRe = body ? new RegExp('(?<![a-z0-9])(?:' + body + ')(?![a-z0-9])') : null;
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
 * "ACME" == "Acme Inc". Same list as the pipeline's company_key. */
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
