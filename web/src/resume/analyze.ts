/**
 * Rule-based resume analyzer: resume text -> suggested role families, seniority levels, cities,
 * sectors and vocabulary skills, each with the evidence behind it. Runs in the browser with no network
 * and no AI, against the keyword lexicon (shared/resume_lexicon.json, see lexicon.ts).
 *
 * Family score = held titles (weighted by recency and tenure) + a headline title + skills/phrases
 * (capped) + qualifications - negative terms. Matching uses the scorer's rule (score/text.ts): lowercase,
 * separators as spaces, word-bounded where a boundary is anything but a letter or digit.
 */
import vocabJson from '../../../shared/vocab.json';
import { LEVELS, type Level } from '../profile/types';
import { CITY_ALIASES } from '../score/geo';
import { Matcher, termRe, tnorm } from '../score/text';
import { DEFAULT_LEXICON, type Lexicon } from './lexicon';
import { type Entry, headingMap, monthIndex, normalizeText, resumeEntries, splitSections, totalMonths } from './parse';

// ---------- tunables ----------

/** Points per held title, times the term weight (0.6-1.0), recency and duration. */
const HELD_TITLE = 10;
/** Recency of a held title by months since it ended. */
const RECENCY: [maxMonthsAgo: number, factor: number][] = [[6, 1.0], [36, 0.8], [Infinity, 0.5]];
/** Duration factor = min(1, DURATION_BASE + months / DURATION_FULL). */
const DURATION_BASE = 0.5;
const DURATION_FULL = 48;
/** Points for a title in the headline (first lines or start of the summary), times the weight; once per family. */
const HEADLINE_TITLE = 6;
const HEADLINE_LINES = 6;
const HEADLINE_SUMMARY_CHARS = 300;
/** Skills/phrases: each term once at its weight, times SKILLS_SECTION_BOOST when in the skills section. */
const SKILLS_SECTION_BOOST = 1.2;
const SKILLS_CAP = 12;
/** Negative term in a held title / anywhere else. */
const NEG_TITLE = -15;
const NEG_BODY = -3;
/** Suggestion cut-offs: share of the top score and absolute minimum; max suggestions. */
const SUGGEST_SHARE = 0.35;
const SUGGEST_MIN = 4;
const MAX_SUGGESTED = 5;
const HIGH_SHARE = 0.6;
const MEDIUM_SHARE = 0.45;
/** Years -> level: below each bound (years) the level applies; director beyond the last. */
const YEARS_LEVELS: [maxYears: number, level: Level][] = [[1, 'entry'], [2, 'entry'], [5, 'mid'], [9, 'senior'], [14, 'lead']];
/** City and sector look-ups. Contact details = the first lines above the first section heading. */
const CITY_HEADER_LINES = 8;
const MAX_CITIES = 3;
const RECENT_ENTRIES = 2;
const SECTOR_RECENT_POINTS = 2;
const SECTOR_MIN = 2;
const MAX_SECTORS = 3;

/** Removed from titles before matching: whom a role reports to is not the role ("Chief of Staff to the
 * CEO" is not a CEO title). */
const TITLE_STRIP_RE = /(?<![a-z0-9])(?:to|for) (?:the )?(?:ceo|cto|cfo|coo|cpo|cxo|md|president|chairman|founders?|co-founders?|founding team)(?![a-z0-9])/g;

function titleNorm(title: string): string {
  return tnorm(title).replace(TITLE_STRIP_RE, ' ').replace(/ {2,}/g, ' ').trim();
}

// ---------- public types ----------

export interface Evidence {
  term: string;
  where: 'title' | 'summary' | 'skills' | 'body' | 'quals';
  points: number;
}

export interface FamilyHit {
  id: string;
  score: number;
  confidence: 'high' | 'medium' | 'low';
  /** sorted by points, highest first; one item per term */
  evidence: Evidence[];
}

export interface ResumeAnalysis {
  /** suggested families, best first (max 5) */
  families: FamilyHit[];
  /** every family with a positive score, best first */
  allFamilies: FamilyHit[];
  /** suggested levels: the current one and the one above */
  levels: Level[];
  levelReason: string;
  /** total years of dated experience, one decimal */
  years: number;
  currentTitle: string | null;
  /** labels are CITY_ALIASES keys */
  cities: { label: string; evidence: string }[];
  sectors: { id: string; evidence: string[] }[];
  /** shared/vocab.json terms found anywhere */
  skills: string[];
  /** length of the normalised text */
  chars: number;
}

export interface AnalyzeOptions {
  now?: Date;
  lexicon?: Lexicon;
}

// ---------- compiled lexicon ----------

interface CTerm {
  term: string;
  norm: string;
  w: number;
  rx: RegExp;
}

interface CFamily {
  id: string;
  titles: CTerm[];
  skills: CTerm[];
  quals: CTerm[];
  negative: CTerm[];
}

interface Compiled {
  families: CFamily[];
  levels: { level: Level; terms: CTerm[] }[];
  sectors: { id: string; terms: CTerm[] }[];
  headings: ReturnType<typeof headingMap>;
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Word-bounded without the optional plural: titles are held in the singular ("designers" in a
 * summary is about colleagues). */
function exactRe(norm: string): RegExp {
  return new RegExp('(?<![a-z0-9])' + escapeRe(norm) + '(?![a-z0-9])');
}

function compileTerms(src: Record<string, number> | readonly string[] | undefined, plural: boolean): CTerm[] {
  const entries: [string, number][] = Array.isArray(src) ? src.map((t) => [t, 1]) : Object.entries(src || {});
  const seen = new Map<string, CTerm>();
  for (const [term, w] of entries) {
    const norm = tnorm(term);
    if (!norm || typeof w !== 'number') continue;
    const prev = seen.get(norm);
    if (!prev || prev.w < w) seen.set(norm, { term, norm, w, rx: plural ? termRe(norm) : exactRe(norm) });
  }
  return [...seen.values()];
}

const compiledCache = new WeakMap<Lexicon, Compiled>();

function compile(lex: Lexicon): Compiled {
  let c = compiledCache.get(lex);
  if (c) return c;
  c = {
    families: Object.entries(lex.families || {}).map(([id, f]) => ({
      id,
      titles: compileTerms(f.titles, false),
      skills: compileTerms({ ...(f.phrases || {}), ...(f.skills || {}) }, true),
      quals: compileTerms(f.quals, true),
      negative: compileTerms(f.negative, false),
    })),
    levels: LEVELS.map((level) => ({ level, terms: compileTerms(lex.levels?.[level], false) })),
    sectors: Object.entries(lex.sectors || {}).map(([id, terms]) => ({ id, terms: compileTerms(terms, true) })),
    headings: headingMap(lex.sections),
  };
  compiledCache.set(lex, c);
  return c;
}

function has(text: string, t: CTerm): boolean {
  return text.includes(t.norm) && t.rx.test(text);
}

interface Span<T> {
  item: T;
  term: CTerm;
  a: number;
  b: number;
}

/** Term matches with their spans, minus any match lying inside a longer one ("product designer"
 * hides "designer" and "product"). */
function spans<T>(text: string, groups: { item: T; terms: CTerm[] }[]): Span<T>[] {
  const all: Span<T>[] = [];
  for (const g of groups) {
    for (const t of g.terms) {
      if (!text.includes(t.norm)) continue;
      const m = t.rx.exec(text);
      if (m) all.push({ item: g.item, term: t, a: m.index, b: m.index + m[0].length });
    }
  }
  return all.filter((s) => !all.some((o) => o.b - o.a > s.b - s.a && o.a <= s.a && o.b >= s.b));
}

/** Best title match per group: highest weight, then longest. */
function bestPerGroup<T>(found: Span<T>[]): Map<T, CTerm> {
  const best = new Map<T, CTerm>();
  for (const s of found) {
    const cur = best.get(s.item);
    if (!cur || s.term.w > cur.w || (s.term.w === cur.w && s.term.norm.length > cur.norm.length)) best.set(s.item, s.term);
  }
  return best;
}

// ---------- scoring ----------

function recency(monthsAgo: number): number {
  return RECENCY.find(([max]) => monthsAgo <= max)![1];
}

function duration(months: number): number {
  return Math.min(1, DURATION_BASE + months / DURATION_FULL);
}

const round1 = (x: number) => Math.round(x * 10) / 10;

class EvidenceBag {
  private readonly m = new Map<string, Evidence>();
  add(term: string, where: Evidence['where'], points: number): void {
    const cur = this.m.get(term);
    if (cur) cur.points += points;
    else this.m.set(term, { term, where, points });
  }
  list(): Evidence[] {
    return [...this.m.values()].map((e) => ({ ...e, points: round1(e.points) })).sort((a, b) => b.points - a.points);
  }
}

interface Texts {
  full: string;
  skills: string;
  headline: string;
  titles: { entry: Entry; norm: string }[];
}

function scoreFamilies(c: Compiled, tx: Texts): FamilyHit[] {
  const bags = new Map<string, EvidenceBag>();
  const score = new Map<string, number>();
  const titleHit = new Set<string>();
  const groups = c.families.map((f) => ({ item: f.id, terms: f.titles }));
  for (const f of c.families) ((bags.set(f.id, new EvidenceBag())), score.set(f.id, 0));
  const add = (id: string, term: string, where: Evidence['where'], pts: number) => {
    bags.get(id)!.add(term, where, pts);
    score.set(id, score.get(id)! + pts);
  };

  // Held titles: the best match per entry and family.
  for (const { entry, norm } of tx.titles) {
    const factor = recency(entry.monthsAgo) * duration(entry.months);
    for (const [id, t] of bestPerGroup(spans(norm, groups))) {
      add(id, t.term, 'title', HELD_TITLE * t.w * factor);
      titleHit.add(id);
    }
  }
  // Headline title, once per family.
  for (const [id, t] of bestPerGroup(spans(tx.headline, groups))) {
    add(id, t.term, 'summary', HEADLINE_TITLE * t.w);
    titleHit.add(id);
  }
  for (const f of c.families) {
    let skillPts = 0;
    for (const t of f.skills) {
      if (!has(tx.full, t)) continue;
      const inSkills = has(tx.skills, t);
      const pts = t.w * (inSkills ? SKILLS_SECTION_BOOST : 1);
      bags.get(f.id)!.add(t.term, inSkills ? 'skills' : 'body', pts);
      skillPts += pts;
    }
    score.set(f.id, score.get(f.id)! + Math.min(SKILLS_CAP, skillPts));
    for (const t of f.quals) if (has(tx.full, t)) add(f.id, t.term, 'quals', t.w);
    for (const t of f.negative) {
      if (tx.titles.some((e) => has(e.norm, t))) add(f.id, t.term, 'title', NEG_TITLE);
      else if (has(tx.full, t)) add(f.id, t.term, 'body', NEG_BODY);
    }
  }
  const hits = c.families
    .map((f) => ({ id: f.id, score: round1(score.get(f.id)!), evidence: bags.get(f.id)!.list() }))
    .filter((h) => h.score > 0)
    .sort((a, b) => b.score - a.score);
  const top = hits[0]?.score || 0;
  return hits.map((h) => ({
    ...h,
    confidence: h.score >= HIGH_SHARE * top && titleHit.has(h.id) ? 'high' : h.score >= MEDIUM_SHARE * top ? 'medium' : 'low',
  }));
}

function suggest(all: FamilyHit[]): FamilyHit[] {
  const top = all[0]?.score || 0;
  return all.filter((h) => h.score >= SUGGEST_SHARE * top && h.score >= SUGGEST_MIN).slice(0, MAX_SUGGESTED);
}

// ---------- levels ----------

const ROMAN_RE = /^(?:i|ii|iii|iv|1|2|3)$/;
const ROMAN_AFTER_RE = /(?<![a-z0-9])(?:sde|engineer|analyst|developer|scientist|associate|manager|consultant|executive)\s*-?\s*$/;
const STUDENT_RE = /(?<![a-z0-9])(?:student|pursuing|undergraduate|final year|fresher|expected (?:19|20)\d\d|class of (?:19|20)\d\d|graduating)(?![a-z0-9])/;
const INTERN_RE = /(?<![a-z0-9])(?:intern|internship|trainee|apprentice)(?![a-z0-9])/;

/** Highest lexicon level named in a title. "i"/"ii"/"iii" count only as the whole title or right after
 * an IC word ("SDE II", "Analyst - I"). */
function titleLevelOf(c: Compiled, normTitle: string): Level | null {
  const found = spans(normTitle, c.levels.map((l) => ({ item: l.level, terms: l.terms }))).filter((s) => {
    if (!ROMAN_RE.test(s.term.norm)) return true;
    return normTitle.trim() === s.term.norm || ROMAN_AFTER_RE.test(normTitle.slice(0, s.a));
  });
  let best = -1;
  for (const s of found) best = Math.max(best, LEVELS.indexOf(s.item));
  return best >= 0 ? LEVELS[best] : null;
}

function yearsLevel(years: number, student: boolean, hasEntries: boolean): Level {
  if (years < 1) return student || !hasEntries ? 'intern' : 'entry';
  for (const [max, level] of YEARS_LEVELS) if (years < max) return level;
  return 'director';
}

function pickLevels(c: Compiled, current: Entry | null, years: number, fullNorm: string, hasEntries: boolean): { levels: Level[]; reason: string } {
  const title = current ? titleNorm(current.title) : '';
  const student = STUDENT_RE.test(fullNorm) || INTERN_RE.test(title);
  const yl = yearsLevel(years, student, hasEntries);
  const tl = title ? titleLevelOf(c, title) : null;
  let idx = LEVELS.indexOf(yl);
  if (tl) {
    const ti = LEVELS.indexOf(tl);
    const yi = LEVELS.indexOf(yl);
    idx = Math.abs(yi - ti) >= 2 ? ti + Math.sign(yi - ti) : ti;
  }
  const levels: Level[] = idx >= LEVELS.length - 1 ? ['director'] : [LEVELS[idx], LEVELS[idx + 1]];
  const parts: string[] = [];
  if (hasEntries) parts.push(`${years} ${years === 1 ? 'year' : 'years'}`);
  else parts.push(student ? 'no dated experience; looks like a student' : 'no dated experience found');
  if (current) parts.push(`current title “${current.title}”`);
  const reason = parts.join('; ');
  return { levels, reason: reason.charAt(0).toUpperCase() + reason.slice(1) };
}

// ---------- cities, sectors, skills ----------

const CITY_TERMS = Object.entries(CITY_ALIASES).map(([label, aliases]) => ({ label, terms: compileTerms(aliases, false) }));

function citiesIn(text: string): string[] {
  const found: { label: string; at: number }[] = [];
  for (const { label, terms } of CITY_TERMS) {
    let at = Infinity;
    for (const t of terms) {
      if (!text.includes(t.norm)) continue;
      const m = t.rx.exec(text);
      if (m) at = Math.min(at, m.index);
    }
    if (at < Infinity) found.push({ label, at });
  }
  return found.sort((a, b) => a.at - b.at).map((f) => f.label);
}

function pickCities(headerNorm: string, recentNorm: string[]): { label: string; evidence: string }[] {
  const out: { label: string; evidence: string }[] = [];
  const push = (label: string, evidence: string) => {
    if (out.length < MAX_CITIES && !out.some((c) => c.label === label)) out.push({ label, evidence });
  };
  for (const label of citiesIn(headerNorm)) push(label, 'contact details');
  for (const t of recentNorm) for (const label of citiesIn(t)) push(label, 'recent role');
  return out;
}

function pickSectors(c: Compiled, fullNorm: string, recentNorm: string[]): { id: string; evidence: string[] }[] {
  return c.sectors
    .map(({ id, terms }) => {
      const hits: { term: string; pts: number }[] = [];
      for (const t of terms) {
        if (!has(fullNorm, t)) continue;
        hits.push({ term: t.term, pts: recentNorm.some((r) => has(r, t)) ? SECTOR_RECENT_POINTS : 1 });
      }
      hits.sort((a, b) => b.pts - a.pts);
      return { id, points: hits.reduce((s, h) => s + h.pts, 0), evidence: hits.map((h) => h.term) };
    })
    .filter((s) => s.points >= SECTOR_MIN)
    .sort((a, b) => b.points - a.points)
    .slice(0, MAX_SECTORS)
    .map(({ id, evidence }) => ({ id, evidence }));
}

let vocabMatcher: Matcher | null = null;

// ---------- entry point ----------

/** Most recent first: smallest monthsAgo, ongoing before ended, later start first. */
function byRecency(a: Entry, b: Entry): number {
  return a.monthsAgo - b.monthsAgo || Number(b.ongoing) - Number(a.ongoing) || b.start - a.start;
}

/** Analyse resume text. `now` (default: today) anchors "Present" and recency; `lexicon` defaults to
 * shared/resume_lexicon.json. */
export function analyzeResume(text: string, opts: AnalyzeOptions = {}): ResumeAnalysis {
  const c = compile(opts.lexicon ?? DEFAULT_LEXICON);
  const now = monthIndex(opts.now ?? new Date());
  const norm = normalizeText(text);
  const sections = splitSections(norm, c.headings);
  const entries = resumeEntries(sections, norm, now);
  const recent = [...entries].sort(byRecency);
  const full = tnorm(norm);
  const headerLines = sections.header.split('\n').slice(0, HEADLINE_LINES).join('\n');
  const tx: Texts = {
    full,
    skills: tnorm(sections.skills),
    headline: titleNorm(headerLines + '\n' + sections.summary.slice(0, HEADLINE_SUMMARY_CHARS)),
    titles: entries.map((entry) => ({ entry, norm: titleNorm(entry.title) })),
  };
  const allFamilies = scoreFamilies(c, tx);
  // Internships count towards years only when there is nothing else.
  const jobs = entries.filter((e) => !INTERN_RE.test(tnorm(e.title)));
  const years = round1(totalMonths(jobs.length ? jobs : entries, now) / 12);
  const current = recent[0] ?? null;
  const { levels, reason } = pickLevels(c, current, years, full, entries.length > 0);
  const recentNorm = recent.slice(0, RECENT_ENTRIES).map((e) => tnorm(e.text));
  vocabMatcher ??= new Matcher(vocabJson as string[]);
  return {
    families: suggest(allFamilies),
    allFamilies,
    levels,
    levelReason: reason,
    years,
    currentTitle: current?.title || null,
    cities: pickCities(tnorm(sections.header.split('\n').slice(0, CITY_HEADER_LINES).join('\n')), recentNorm),
    sectors: pickSectors(c, full, recentNorm),
    skills: vocabMatcher.hits(full),
    chars: norm.length,
  };
}
