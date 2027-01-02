/**
 * Profile-driven job scorer (spec §3.2), derived from an earlier Python scorer (`score_job` and
 * `apply_source_rules`), applied to the compact record. Weights: track 30, domain 20, asks 20, seniority 10,
 * location 20, plus a +3 VC-board boost. Returns null for jobs that match no selected family or that
 * the profile excludes.
 */
import familiesJson from '../../../shared/families.json';
import vocabJson from '../../../shared/vocab.json';
import type { JobRecord } from '../data/types';
import { LEVELS, type Level, type Profile } from '../profile/types';
import { CITY_ALIASES, INDIA_TERMS, lnorm, NON_INDIA_REGIONS, NOT_INDIA_COUNTRIES, REMOTE_TERMS, UNKNOWN_LOCATIONS } from './geo';
import { companyKey, Matcher, termRe, tnorm } from './text';

export interface Family {
  id: string;
  label: string;
  title_terms: string[];
  domain_terms: string[];
  ask_terms: string[];
  exclude_terms: string[];
}

export interface FamilyLibrary {
  version: number;
  families: Family[];
  sectors: Record<string, string[]>;
  generic_title_terms: string[];
}

export const LIBRARY = familiesJson as FamilyLibrary;
export const VOCAB = vocabJson as string[];
export const FAMILIES: Family[] = LIBRARY.families;
export const SECTORS: string[] = Object.keys(LIBRARY.sectors);

export interface ScoreResult {
  /** record id */
  i: string;
  score: number;
  /** matched family id */
  family: string;
  reason: string;
}

/** Tunables. The weights follow the original Python scorer; the description shares are a little more generous than
 * its 0.4 cap because the vocabulary is curated (no free-text boilerplate matching). */
export const WEIGHTS = { track: 30, domain: 20, asks: 20, seniority: 10, location: 20 };
const DESC_ONLY_TRACK = 0.3; // track factor when only the description (feature ids) matched
const DESC_ONLY_MIN = 3; // domain-term hits needed for a description-only family match
const DESC_CAP = 0.7; // max share of domain / asks that description hits alone can earn
const DOMAIN_DENOM = { title: 3, desc: 6 };
const ASKS_DENOM = { title: 4, desc: 5 };
const SHORT_DESC_IDS = 3; // fewer feature ids than this = short or missing description
const SHORT_DESC_CREDIT = 0.4; // neutral description share for short descriptions with a title hit
const VC_BOARD_BOOST = 3;
// Resume fit (profile.skills): up to SKILL_POINTS of the 100, the other components scaled to make room.
// Each skill is weighted by rarity across today's records (idf), so "pyspark" counts more than "excel";
// skills in more than SKILL_COMMON of records are ignored. A job reaches full fit when its matched weight
// is SKILL_TARGET of the profile's SKILL_TOP_K rarest skills.
const SKILL_POINTS = 15;
const SKILL_COMMON = 0.25;
const SKILL_TOP_K = 5;
const SKILL_TARGET = 0.6;
const VC_BOOST_FAMILIES = new Set(['vc_investing', 'founders_office']);
const TITLE_STRIP = ['office of the cto', 'office of the cfo', 'office of the cpo'].map((p) => termRe(tnorm(p)));

// Individual-contributor rule (profile.leadershipOnly) (ic_engineering).
const IC_TITLES = new Matcher(['engineer', 'developer', 'sde', 'scientist']);
const IC_LEADERSHIP = new Matcher(['head', 'director', 'vp', 'vice president', 'chief', 'principal', 'staff', 'manager']);
const IC_FOUNDING = new Matcher(['founding']);
const FOUNDING_IC_FACTOR = 0.5;

// Seniority detection on the normalised title. The highest level found wins, except intern.
const SEN_INTERN = new Matcher(['intern', 'internship', 'trainee', 'apprentice']);
const SEN_DIRECTOR = new Matcher([
  'director', 'vp', 'svp', 'evp', 'vice president', 'head', 'chief', 'cto', 'ceo', 'cfo', 'coo', 'cpo', 'cmo', 'cro',
  'cbo', 'chro', 'founder', 'co-founder', 'cofounder', 'general manager', 'managing director', 'general partner',
  'managing partner', 'venture partner', 'investment partner', 'operating partner', 'country manager', 'president',
]);
const SEN_LEAD = new Matcher(['lead', 'manager', 'staff', 'principal', 'architect', 'senior manager', 'team lead']);
/** "<function> manager" titles that are usually mid-level ICs, not people managers. */
const ROLE_MANAGER = new Matcher([
  'product manager', 'account manager', 'project manager', 'program manager', 'relationship manager',
  'community manager', 'success manager', 'territory manager', 'brand manager', 'category manager',
  'marketing manager', 'content manager', 'social media manager', 'campaign manager', 'implementation manager',
  'onboarding manager', 'partner manager', 'partnerships manager', 'office manager', 'crm manager', 'growth manager',
]);
const SEN_SENIOR = new Matcher(['senior', 'sr', 'sr.', 'iii', 'iv', 'senior associate']);
const SEN_ENTRY = new Matcher(['junior', 'jr', 'jr.', 'associate', 'graduate', 'fresher', 'new grad', 'entry level', 'entry-level']);

/** Seniority level of a normalised title, and whether any level word was present. */
export function titleLevel(title: string): [Level, boolean] {
  if (SEN_INTERN.any(title)) return ['intern', true];
  if (SEN_DIRECTOR.any(title)) return ['director', true];
  const senior = SEN_SENIOR.any(title);
  const entry = SEN_ENTRY.any(title);
  if (SEN_LEAD.any(title)) {
    // "Product Manager" is a mid IC role; "Senior Product Manager" senior; "Associate PM" entry.
    const leadWords = title.replace(/\bmanager\b/g, ' ');
    const stillLead = ROLE_MANAGER.any(title) ? SEN_LEAD.any(leadWords) : true;
    if (stillLead) return ['lead', true];
    return [senior ? 'senior' : entry ? 'entry' : 'mid', true];
  }
  if (senior) return ['senior', true];
  if (entry) return ['entry', true];
  return ['mid', false];
}

interface CompiledFamily {
  id: string;
  label: string;
  title: Matcher;
  exclude: Matcher;
  famDomain: Set<number>; // family domain term ids (for the family match)
  domain: Set<number>; // family domain + selected sector term ids (for the domain component)
  asks: Set<number>;
}

export interface CompiledProfile {
  families: CompiledFamily[];
  /** every selected family's title terms in one regex, and the union of their domain ids: a record that
   * hits neither (well enough) cannot match any family, so it is rejected before the per-family work */
  anyTitle: Matcher;
  anyDomain: Set<number>;
  /** resume skill vocab ids -> idf weight (filled by weighSkills; empty = no resume fit) */
  skills: Map<number, number>;
  skillTarget: number;
  vcBoost: boolean;
  neverTitles: Matcher;
  neverCompanies: Set<string>;
  cities: Matcher;
  hasCities: boolean;
  levels: Set<Level>;
  leadershipOnly: boolean;
  remoteIndia: boolean;
  remoteOnly: boolean;
  globalRemote: boolean;
  relocate: boolean;
  anywhere: boolean;
  indiaFirst: number;
  vocab: string[];
  /** lazily filled: normalised vocab term and its word-bounded regex, by term id (shared per vocab) */
  vocabNorm: (string | undefined)[];
  vocabRe: (RegExp | undefined)[];
}

const INDIA = new Matcher(INDIA_TERMS, lnorm);
const REMOTE = new Matcher(REMOTE_TERMS, lnorm);
const NON_INDIA = new Matcher(NON_INDIA_REGIONS, lnorm);
const NOT_INDIA = new Matcher(NOT_INDIA_COUNTRIES, lnorm);
const INDIA_WORD = new Matcher(['india'], lnorm);

const hasOwn = (o: object, k: string): boolean => Object.prototype.hasOwnProperty.call(o, k);

/** Normalised vocab terms and their regexes, kept per vocab array across scoring passes. */
const VOCAB_CACHE = new WeakMap<string[], { norm: (string | undefined)[]; re: (RegExp | undefined)[] }>();
const VOCAB_INDEX = new WeakMap<string[], Map<string, number>>();

function vocabIndex(vocab: string[]): Map<string, number> {
  let index = VOCAB_INDEX.get(vocab);
  if (!index) {
    index = new Map<string, number>();
    vocab.forEach((t, i) => index!.set(String(t).trim().toLowerCase(), i));
    VOCAB_INDEX.set(vocab, index);
  }
  return index;
}

function ids(terms: readonly string[], index: Map<string, number>): number[] {
  const out: number[] = [];
  for (const t of terms) {
    const id = typeof t === 'string' ? index.get(t.trim().toLowerCase()) : undefined;
    if (id !== undefined) out.push(id);
  }
  return out;
}

function stringList(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [];
}

/** Precompute everything that depends only on the profile, once per scoring pass. */
export function compileProfile(profile: Profile, library: FamilyLibrary = LIBRARY, vocab: string[] = VOCAB): CompiledProfile {
  const index = vocabIndex(vocab);
  const sectorIds = stringList(profile.sectors).flatMap((s) => (hasOwn(library.sectors, s) ? ids(library.sectors[s], index) : []));
  const byId = new Map(library.families.map((f) => [f.id, f]));
  const overrides = profile.titleTermOverrides && typeof profile.titleTermOverrides === 'object' ? profile.titleTermOverrides : {};
  const families: CompiledFamily[] = [];
  const titleTerms: string[] = [];
  const anyDomain = new Set<number>();
  for (const id of stringList(profile.families)) {
    const f = byId.get(id);
    if (!f) continue;
    const override = hasOwn(overrides, id) ? stringList(overrides[id]) : [];
    const terms = override.length ? override : f.title_terms;
    const famDomain = new Set(ids(f.domain_terms, index));
    titleTerms.push(...terms);
    famDomain.forEach((d) => anyDomain.add(d));
    families.push({
      id,
      label: f.label,
      title: new Matcher(terms),
      exclude: new Matcher(f.exclude_terms),
      famDomain,
      domain: new Set([...famDomain, ...sectorIds]),
      asks: new Set(ids(f.ask_terms, index)),
    });
  }
  const cityTerms = stringList(profile.cities).flatMap((c) => (hasOwn(CITY_ALIASES, c) ? CITY_ALIASES[c] : [c]));
  let vc = VOCAB_CACHE.get(vocab);
  if (!vc) VOCAB_CACHE.set(vocab, (vc = { norm: [], re: [] }));
  const indiaFirst = Number(profile.indiaFirst);
  return {
    families,
    anyTitle: new Matcher(titleTerms),
    anyDomain,
    skills: new Map(ids(stringList(profile.skills), index).map((id) => [id, 1])),
    skillTarget: 0,
    vcBoost: families.some((f) => VC_BOOST_FAMILIES.has(f.id)),
    neverTitles: new Matcher(stringList(profile.neverTitles)),
    neverCompanies: new Set(stringList(profile.neverCompanies).map(companyKey).filter(Boolean)),
    cities: new Matcher(cityTerms, lnorm),
    hasCities: cityTerms.length > 0,
    levels: new Set(stringList(profile.seniority).filter((l): l is Level => (LEVELS as string[]).includes(l))),
    leadershipOnly: !!profile.leadershipOnly,
    remoteIndia: !!profile.remoteIndia,
    remoteOnly: !!profile.remoteOnly,
    globalRemote: !!profile.globalRemote,
    relocate: !!profile.relocate,
    anywhere: !!profile.anywhere,
    indiaFirst: Number.isFinite(indiaFirst) ? Math.min(1, Math.max(0, indiaFirst)) : 1,
    vocab,
    vocabNorm: vc.norm,
    vocabRe: vc.re,
  };
}

function normTitle(raw: string): string {
  const t = tnorm(raw);
  if (!t.includes('office of')) return t;
  let out = t;
  for (const rx of TITLE_STRIP) out = out.replace(rx, ' ');
  return out.replace(/\s+/g, ' ').trim();
}

/** Everything about a record that does not depend on the profile. Cached per record object, so the
 * wizard's live preview and filter changes rescore without redoing the text work. Only the title is
 * normalised up front; the rest is filled in once a family has matched (most records never get there). */
interface Prepared {
  title: string;
  /** companyKey, computed on first use (only profiles with never-show companies need it) */
  company?: string;
  rest?: PreparedRest;
}

interface PreparedRest {
  level: Level;
  levelKnown: boolean;
  loc: string;
  india: boolean;
  remote: boolean;
  nonIndia: boolean;
  first: string;
}

const PREPARED = new WeakMap<JobRecord, Prepared>();
const NO_IDS: number[] = [];

function prepTitle(rec: JobRecord): Prepared {
  let p = PREPARED.get(rec);
  if (!p) {
    p = { title: normTitle(rec.t) };
    PREPARED.set(rec, p);
  }
  return p;
}

function prepRest(rec: JobRecord, p: Prepared): PreparedRest {
  if (p.rest) return p.rest;
  const [level, levelKnown] = titleLevel(p.title);
  const rawLoc = typeof rec.l === 'string' ? rec.l : '';
  let loc = lnorm(rawLoc);
  if (UNKNOWN_LOCATIONS.has(loc)) loc = '';
  return (p.rest = {
    level,
    levelKnown,
    loc,
    // The ATS remote flag is unreliable, so trust the location text when there is one.
    remote: REMOTE.any(loc) || (rec.r === 1 && !loc),
    india: loc ? INDIA.any(loc) && (INDIA_WORD.any(loc) || !NOT_INDIA.any(loc)) : rec.g === 'in',
    nonIndia: NON_INDIA.any(loc),
    first: rawLoc.split(/[,·]/)[0].trim() || 'India',
  });
}

/** The fully prepared record (title, level and location flags). */
export function prepare(rec: JobRecord): Prepared & PreparedRest {
  const p = prepTitle(rec);
  return { ...p, ...prepRest(rec, p) };
}

/** Title hits count fully; description-only hits are capped; desc_floor is the neutral share used for
 * short descriptions. */
function component(tHits: number, dHits: number, denom: { title: number; desc: number }, floor: number): number {
  return Math.min(1, tHits / denom.title + Math.max(floor, Math.min(DESC_CAP, dHits / denom.desc)));
}

/** Split the record's feature ids in `set` into title hits and description-only hits (term strings). */
function splitHits(f: readonly number[], title: string, set: Set<number>, cp: CompiledProfile): [string[], string[]] {
  const th: string[] = [];
  const dh: string[] = [];
  for (const id of f) {
    if (!set.has(id)) continue;
    const term = cp.vocab[id];
    if (term === undefined) continue;
    let norm = cp.vocabNorm[id];
    let rx = cp.vocabRe[id];
    if (norm === undefined || !rx) {
      norm = cp.vocabNorm[id] = tnorm(term);
      rx = cp.vocabRe[id] = termRe(norm);
    }
    (norm && title.includes(norm) && rx.test(title) ? th : dh).push(term);
  }
  return [th, dh];
}

function seniorityFactor(level: Level, known: boolean, cp: CompiledProfile): [number, Level] {
  if (cp.levels.size === 0 || cp.levels.has(level)) return [1, level];
  const at = LEVELS.indexOf(level);
  let dist = LEVELS.length;
  for (const l of cp.levels) dist = Math.min(dist, Math.abs(LEVELS.indexOf(l) - at));
  // Outside the chosen levels: ranked lower, never zeroed. An unlabelled title is only a guess at "mid".
  const f = dist === 1 ? 0.5 : 0.25;
  return [known ? f : Math.max(f, 0.5), level];
}

function locationFactor(p: PreparedRest, cp: CompiledProfile): [number, string] {
  const [f, label] = placeFactor(p, cp);
  // No location preference: every place earns the full location share (the label still says where).
  return [cp.anywhere ? 1 : f, label];
}

function placeFactor(p: PreparedRest, cp: CompiledProfile): [number, string] {
  const { loc, remote, india, first } = p;
  if (india) {
    if (cp.hasCities && cp.cities.any(loc)) return [1, first];
    // With no cities chosen, any India job is fine, remote ones included.
    if (remote) return [cp.remoteIndia || cp.remoteOnly || !cp.hasCities ? 1 : 0.85, 'remote (India)'];
    // On-site India roles rank lower only when the visitor explicitly asked for remote roles only.
    if (cp.remoteOnly) return [0.5, first];
    return [cp.hasCities ? 0.9 : 1, first];
  }
  if (remote && !p.nonIndia) {
    return [cp.globalRemote ? 0.4 + 0.3 * (1 - cp.indiaFirst) : 0.2, 'remote (global)'];
  }
  if (!loc) return [0.5, 'location unknown'];
  return [cp.relocate ? 0.4 : 0.1, remote ? 'remote (region-restricted)' : 'abroad'];
}

/** Score one record, or null when no selected family matches or the profile excludes it. */
export function scoreRecord(rec: JobRecord, cp: CompiledProfile): ScoreResult | null {
  const p = prepTitle(rec);
  const title = p.title;
  const f = Array.isArray(rec.f) ? rec.f : NO_IDS;

  // Fast reject: no selected family's title term and too few of their domain terms to match on the
  // description alone.
  if (!cp.anyTitle.any(title)) {
    let d = 0;
    for (let k = 0; k < f.length && d < DESC_ONLY_MIN; k++) if (cp.anyDomain.has(f[k])) d++;
    if (d < DESC_ONLY_MIN) return null;
  }

  if (cp.neverTitles.size && cp.neverTitles.any(title)) return null;
  if (cp.neverCompanies.size && cp.neverCompanies.has((p.company ??= companyKey(rec.c)))) return null;

  let foundingIc = false;
  if (cp.leadershipOnly && IC_TITLES.any(title) && !IC_LEADERSHIP.any(title)) {
    if (!IC_FOUNDING.any(title)) return null;
    foundingIc = true;
  }

  // Track: the best selected family. A title hit beats a description-only match; then 2*title + desc.
  let best: CompiledFamily | null = null;
  let bestTitle = false;
  let bestKey = -1;
  for (const fam of cp.families) {
    const t = fam.title.count(title);
    let d = 0;
    for (const id of f) if (fam.famDomain.has(id)) d++;
    if (t === 0 && d < DESC_ONLY_MIN) continue;
    if (fam.exclude.size && fam.exclude.any(title)) continue;
    const key = (t > 0 ? 1000 : 0) + 2 * t + d;
    if (key > bestKey) {
      best = fam;
      bestKey = key;
      bestTitle = t > 0;
    }
  }
  if (!best) return null;

  const rest = prepRest(rec, p);
  let trackF = bestTitle ? 1 : DESC_ONLY_TRACK;
  const floor = bestTitle && f.length < SHORT_DESC_IDS ? SHORT_DESC_CREDIT : 0;
  const [domTitle, domDesc] = splitHits(f, title, best.domain, cp);
  const [askTitle, askDesc] = splitHits(f, title, best.asks, cp);
  const domainF = component(domTitle.length, domDesc.length, DOMAIN_DENOM, floor);
  const asksF = component(askTitle.length, askDesc.length, ASKS_DENOM, floor);
  let [senF] = seniorityFactor(rest.level, rest.levelKnown, cp);
  if (foundingIc) {
    trackF *= FOUNDING_IC_FACTOR;
    senF *= FOUNDING_IC_FACTOR;
  }
  const [locF, locLabel] = locationFactor(rest, cp);

  let total =
    WEIGHTS.track * trackF +
    WEIGHTS.domain * domainF +
    WEIGHTS.asks * asksF +
    WEIGHTS.seniority * senF +
    WEIGHTS.location * locF;
  const boosted = cp.vcBoost && rec.s === 'v';
  if (boosted) total += VC_BOARD_BOOST;

  let skillHits: string[] = [];
  if (cp.skillTarget > 0) {
    const hits: [string, number][] = [];
    let got = 0;
    for (const id of f) {
      const w = cp.skills.get(id);
      if (w) (got += w), hits.push([cp.vocab[id], w]);
    }
    total = total * ((100 - SKILL_POINTS) / 100) + SKILL_POINTS * Math.min(1, got / cp.skillTarget);
    skillHits = hits.sort((x, y) => y[1] - x[1]).map(([t]) => t);
  }

  const label = best.label + (foundingIc ? ' (founding IC)' : bestTitle ? '' : ' (desc only)');
  const domainHits = [...domTitle, ...domDesc];
  const askHits = [...askTitle, ...askDesc];
  const parts = [
    label,
    domainHits.slice(0, 3).join(', ') || 'no domain match',
    'asks: ' + (askHits.slice(0, 3).join(', ') || 'none'),
    locLabel,
  ];
  if (skillHits.length) parts.push('your skills: ' + skillHits.slice(0, 3).join(', '));
  if (boosted) parts.push('VC portfolio');
  return { i: rec.i, score: Math.max(0, Math.min(100, Math.round(total))), family: best.id, reason: parts.join(' · ') };
}

/** Weigh the profile's resume skills by rarity across `records` (see SKILL_*). Skills no record mentions,
 * or too common to tell jobs apart, are dropped; with none left there is no resume fit. */
export function weighSkills(cp: CompiledProfile, records: readonly JobRecord[]): void {
  cp.skillTarget = 0;
  if (!cp.skills.size || !records.length) return cp.skills.clear();
  const df = new Map<number, number>();
  for (const r of records) {
    if (!Array.isArray(r.f)) continue;
    for (const id of r.f) if (cp.skills.has(id)) df.set(id, (df.get(id) ?? 0) + 1);
  }
  const n = records.length;
  for (const id of [...cp.skills.keys()]) {
    const d = df.get(id) ?? 0;
    if (!d || d / n > SKILL_COMMON) cp.skills.delete(id);
    else cp.skills.set(id, Math.log((n + 1) / (d + 1)));
  }
  const top = [...cp.skills.values()].sort((a, b) => b - a).slice(0, SKILL_TOP_K);
  cp.skillTarget = SKILL_TARGET * top.reduce((a, b) => a + b, 0);
}

/** Score every record; the non-null results, best first (ties keep the input order, newest first). */
export function scoreAll(records: readonly JobRecord[], profile: Profile): ScoreResult[] {
  const cp = compileProfile(profile);
  weighSkills(cp, records);
  const out: ScoreResult[] = [];
  for (const r of records) {
    const s = scoreRecord(r, cp);
    if (s) out.push(s);
  }
  return out.sort((a, b) => b.score - a.score);
}
