/**
 * Pure resume-text parsing for the rule-based analyzer: normalisation, section splitting, date ranges,
 * experience entries and total experience. Input is text as pdf.js or mammoth extract it (one item per
 * line, bullets, sometimes merged columns). No lexicon weights here; only heading variants come in.
 *
 * Months are plain indexes (year * 12 + month, January = 0), so ranges are integer arithmetic.
 */
import type { SectionName } from './lexicon';
import { tnorm } from '../score/text';

// ---------- normalisation ----------

const LIGATURES: Record<string, string> = { '\ufb00': 'ff', '\ufb01': 'fi', '\ufb02': 'fl', '\ufb03': 'ffi', '\ufb04': 'ffl', '\ufb05': 'st', '\ufb06': 'st' };

/** Unicode clean-up that keeps line breaks: dashes, bullets, quotes, nbsp, ligatures, zero-width
 * characters; spaces collapsed and lines trimmed; at most one blank line in a row. */
export function normalizeText(text: string): string {
  if (typeof text !== 'string' || !text) return '';
  return text
    .replace(/\r\n?/g, '\n')
    .replace(/[\u200b-\u200d\u2060\ufeff\u00ad]/g, '')
    .replace(/[\ufb00-\ufb06]/g, (c) => LIGATURES[c] || c)
    .replace(/[\u2010\u2011]/g, '-')
    .replace(/[\u2012-\u2015\u2212\u2e3a\u2e3b]/g, '\u2013')
    .replace(/[\u2018\u2019\u201b\u2032`]/g, "'")
    .replace(/[\u201c\u201d\u201f\u2033]/g, '"')
    .replace(/[\u25cf\u2022\u25aa\u25ab\u25e6\u2023\u2219\u25a0\u25a1\u27a2\u25ba\u25b6\u2713\u2714\u2756\u25c6\u25cb\u29bf\u2043\uf0b7\uf0a7\uf0d8\uf076\uf0fc]/g, '\u2022')
    .replace(/[\t\u00a0\u2000-\u200a\u202f\u205f\u3000]/g, ' ')
    .split('\n')
    .map((l) => l.replace(/ {2,}/g, ' ').trim())
    .join('\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

/** Lines starting with a bullet character or a "- " / "* " marker. */
export function isBullet(line: string): boolean {
  return /^(?:\u2022|[-*\u2013>]\s|\d{1,2}[.)]\s)/.test(line);
}

function words(line: string): number {
  return line.split(/\s+/).filter(Boolean).length;
}

// ---------- sections ----------

export type SectionKey = 'header' | SectionName | 'other';
export type Sections = Record<SectionKey, string>;

/** Built-in heading variants, merged with the lexicon's `sections`. `other` headings end a section
 * without starting a known one. */
export const DEFAULT_HEADINGS: Record<SectionName | 'other', string[]> = {
  summary: ['summary', 'profile', 'professional summary', 'profile summary', 'career summary', 'about me', 'about', 'objective', 'career objective', 'executive summary', 'overview', 'professional profile'],
  experience: ['experience', 'work experience', 'professional experience', 'employment history', 'work history', 'career history', 'employment', 'experience summary', 'relevant experience', 'internships', 'internship experience', 'professional background'],
  skills: ['skills', 'technical skills', 'key skills', 'core skills', 'core competencies', 'competencies', 'skills and tools', 'tools', 'areas of expertise', 'expertise', 'technologies', 'skill set', 'tech stack'],
  education: ['education', 'academic background', 'academics', 'educational qualifications', 'academic qualifications', 'qualifications', 'education and training'],
  certifications: ['certifications', 'certificates', 'licenses and certifications', 'courses', 'certifications and courses', 'training'],
  projects: ['projects', 'personal projects', 'key projects', 'academic projects', 'side projects'],
  other: ['achievements', 'awards', 'awards and achievements', 'honors', 'honours', 'languages', 'interests', 'hobbies', 'publications', 'extracurricular activities', 'extra curricular activities', 'volunteering', 'volunteer experience', 'references', 'personal details', 'declaration', 'positions of responsibility', 'leadership', 'activities', 'patents', 'speaking'],
};

export type HeadingMap = Map<string, SectionName | 'other'>;

/** Normalised heading text -> section. Lexicon variants win over the built-in ones. */
export function headingMap(extra: Partial<Record<SectionName, string[]>> = {}): HeadingMap {
  const m: HeadingMap = new Map();
  const add = (sec: SectionName | 'other', list: readonly string[] | undefined) => {
    for (const h of list || []) {
      const k = headingKey(h);
      if (k) m.set(k, sec);
    }
  };
  for (const [sec, list] of Object.entries(DEFAULT_HEADINGS)) add(sec as SectionName | 'other', list);
  for (const [sec, list] of Object.entries(extra)) add(sec as SectionName, list);
  return m;
}

function headingKey(line: string): string {
  let s = line.replace(/^[\u2022\-*#=\s]+|[\s:\-=_.]+$/g, '');
  if (/^(?:[A-Za-z] ){3,}[A-Za-z]$/.test(s)) s = s.replace(/ /g, ''); // "E X P E R I E N C E"
  return tnorm(s).replace(/\band\b/g, 'and');
}

/** The section a line heads, or null. A heading is a short line (at most 5 words) equal to a known
 * variant, in any case, optionally with a trailing colon. */
export function headingOf(line: string, headings: HeadingMap): SectionName | 'other' | null {
  if (!line || line.length > 60 || isBullet(line)) return null;
  const k = headingKey(line);
  if (!k || words(k) > 5) return null;
  return headings.get(k) ?? headings.get(k.replace(/ & /g, ' and ')) ?? null;
}

/** Split into sections by heading lines. `header` is everything above the first heading. */
export function splitSections(text: string, headings: HeadingMap = headingMap()): Sections {
  const out: Record<SectionKey, string[]> = { header: [], summary: [], experience: [], skills: [], education: [], certifications: [], projects: [], other: [] };
  let cur: SectionKey = 'header';
  for (const line of normalizeText(text).split('\n')) {
    const h = headingOf(line, headings);
    if (h) cur = h;
    else out[cur].push(line);
  }
  const res = {} as Sections;
  for (const k of Object.keys(out) as SectionKey[]) res[k] = out[k].join('\n').trim();
  return res;
}

// ---------- dates ----------

/** Month index (year * 12 + month) of a Date. */
export function monthIndex(d: Date): number {
  return d.getFullYear() * 12 + d.getMonth();
}

const MON = 'jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?';
const MON_KEYS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
const POINT = `(?:(?:${MON})\\.?\\s*,?\\s*'?\\s*\\d{2}(?:\\d{2})?|\\d{1,2}\\s*[/.]\\s*\\d{4}|\\d{4})`;
const PRESENT = "present|current(?:ly)?|now|till\\s+date|to\\s+date|till\\s+now|ongoing|today|date";
const RANGE_SEP = '\\s*(?:[-\u2013\u2014~]+|to|till|until|through|upto)\\s*';
const RANGE_RE = new RegExp(`(?<![a-z0-9])(${POINT})${RANGE_SEP}(${POINT}|${PRESENT}|\\d{2})(?![a-z0-9])`, 'gi');
const SINCE_RE = new RegExp(`(?<![a-z0-9])(?:since|from)\\s+(${POINT})(?![a-z0-9])|(?<![a-z0-9])(${POINT})\\s*(?:onwards|[-\u2013]\\s*$)`, 'gi');
const PRESENT_RE = new RegExp(`^(?:${PRESENT})$`, 'i');

export interface DateRange {
  /** month index */
  start: number;
  /** month index; `now` when ongoing (clamped to `now` when later) */
  end: number;
  ongoing: boolean;
  /** the matched text */
  raw: string;
}

/** Year-only dates sit mid-year, so "2019 - 2022" is about three years. */
const YEAR_ONLY_MONTH = 5;
const MIN_YEAR = 1950;

function fullYear(yy: number, now: number): number {
  const nowYear = Math.floor(now / 12);
  const c = Math.floor(nowYear / 100) * 100;
  return c + yy <= nowYear + 1 ? c + yy : c - 100 + yy;
}

function parsePoint(s: string, now: number): number | null {
  const t = s.toLowerCase().replace(/\s+/g, ' ').trim();
  const mon = new RegExp(`^(${MON})\\.?\\s*,?\\s*'?\\s*(\\d{2}(?:\\d{2})?)$`).exec(t);
  let y: number;
  let m: number;
  if (mon) {
    m = MON_KEYS.indexOf(mon[1].slice(0, 3));
    y = mon[2].length === 4 ? Number(mon[2]) : fullYear(Number(mon[2]), now);
  } else {
    const num = /^(\d{1,2})\s*[/.]\s*(\d{4})$/.exec(t);
    if (num) {
      m = Number(num[1]) - 1;
      y = Number(num[2]);
      if (m < 0 || m > 11) return null;
    } else if (/^\d{4}$/.test(t)) {
      y = Number(t);
      m = YEAR_ONLY_MONTH;
    } else return null;
  }
  if (y < MIN_YEAR || y > Math.floor(now / 12) + 1) return null;
  return y * 12 + m;
}

/** Every date range in a line or text: "Jan 2021 – Present", "January 2021 - Mar 2023", "2019-22",
 * "2019 – 2022", "03/2018 – 06/2020", "Mar'19 - Jun'21", "2020 - till date", "since 2020". */
export function parseDates(text: string, now: number): DateRange[] {
  const out: DateRange[] = [];
  const taken: [number, number][] = [];
  for (const m of text.matchAll(RANGE_RE)) {
    const start = parsePoint(m[1], now);
    if (start === null) continue;
    let end: number | null;
    let ongoing = false;
    const e = m[2].trim();
    if (PRESENT_RE.test(e)) ((end = now), (ongoing = true));
    else if (/^\d{2}$/.test(e)) {
      if (!/^\d{4}$/.test(m[1].trim())) continue; // "Jan 2019 - 22" is not a range
      const sy = Math.floor(start / 12);
      let ey = Math.floor(sy / 100) * 100 + Number(e);
      if (ey < sy) ey += 100;
      end = ey * 12 + YEAR_ONLY_MONTH;
      if (ey > Math.floor(now / 12) + 1) continue;
    } else end = parsePoint(e, now);
    if (end === null || end < start) continue;
    if (end >= now) ((end = now), (ongoing = ongoing || end === now));
    out.push({ start, end, ongoing, raw: m[0] });
    taken.push([m.index!, m.index! + m[0].length]);
  }
  for (const m of text.matchAll(SINCE_RE)) {
    if (taken.some(([a, b]) => m.index! < b && m.index! + m[0].length > a)) continue;
    const start = parsePoint(m[1] || m[2], now);
    if (start === null || start > now) continue;
    out.push({ start, end: now, ongoing: true, raw: m[0] });
  }
  return out;
}

// ---------- experience entries ----------

export interface Entry {
  /** job title as written (the best title-looking segment near the dates) */
  title: string;
  /** every line of the entry, header lines included */
  text: string;
  start: number;
  end: number;
  ongoing: boolean;
  months: number;
  /** months since the entry ended (0 when ongoing) */
  monthsAgo: number;
}

function wordRe(list: string): RegExp {
  return new RegExp('(?<![a-z0-9])(?:' + list.replace(/\s+/g, ' ').trim().split(' ').map((w) => w.replace(/_/g, '\\s+')).join('|') + ')(?![a-z0-9])', 'gi');
}

/** Role words make a segment look like a job title (2 points each); area words help a little (1). */
const ROLE_WORD_RE = wordRe(String.raw`manager engineer developer analyst designer lead head director intern internship trainee associate
  consultant founder co-founder cofounder officer executive specialist scientist architect vp avp svp evp vice_president president
  partner principal chief ceo cto cfo coo cpo cmo chro cbo cxo gm md pm apm spm gpm em sde sde-?\d sdet swe advisor adviser
  strategist coordinator administrator generalist recruiter writer editor accountant controller investor apprentice representative
  researcher owner fellow assistant secretary programmer tester devops sre auditor banker teacher professor mts member_of_technical_staff`);
const AREA_WORD_RE = wordRe(String.raw`engineering design product marketing sales account investment operations growth hr talent
  business_development bd success support strategy finance staff qa analytics data`);

function titleScore(seg: string): number {
  const t = seg.toLowerCase();
  return 2 * (t.match(ROLE_WORD_RE) || []).length + (t.match(AREA_WORD_RE) || []).length;
}

function hasRoleWord(seg: string): boolean {
  return (seg.toLowerCase().match(ROLE_WORD_RE) || []).length > 0;
}

const SEG_SPLIT_RE = /\s+[|\u2013\u2014]\s+|\s*\|\s*|\s+-\s+|\s+at\s+|\s+@\s+|\s{2,}/;

function segments(line: string): string[] {
  return line
    .split(SEG_SPLIT_RE)
    .map((s) => s.replace(/^[\s,;:()\-\u2013\u2014\u2022]+|[\s,;:(\-\u2013\u2014]+$/g, '').trim())
    .filter((s) => s && /[a-z]/i.test(s));
}

/** Education lines, skipped when scanning the whole document for dated entries. */
const EDU_RE = /(?<![a-z0-9])(?:b\.?\s?tech|m\.?\s?tech|b\.?e|mba|pgdm|pgp|b\.?com|m\.?com|b\.?sc|m\.?sc|b\.?a|bba|bca|mca|bachelor'?s?|master'?s?|university|college|institute|school|class (?:x|xii)|hsc|ssc|cbse|icse|iit|iim|nit|bits|nid|degree|ph\.?d|diploma|cgpa|gpa|graduat\w*)(?![a-z0-9])/i;

function isHeaderLine(line: string): boolean {
  return !!line && !isBullet(line) && words(line) <= 12 && line.length <= 100;
}

/** Group lines into entries around date ranges. The title is the most title-like short segment on the
 * date line, the up to two short lines above it, or (when neither has one) the two lines below it.
 * With `skipEducation`, date lines whose header reads like education (and has no title word) are
 * dropped: used when scanning a whole document that has no experience section. */
export function experienceEntries(expText: string, now: number, skipEducation = false): Entry[] {
  const lines = normalizeText(expText).split('\n');
  const dated: { i: number; range: DateRange }[] = [];
  lines.forEach((line, i) => {
    if (isBullet(line) && words(line) > 10) return;
    const r = parseDates(line, now);
    if (r.length) dated.push({ i, range: r[0] });
  });
  const heads: { first: number; i: number; range: DateRange; title: string; header: string }[] = [];
  dated.forEach(({ i, range }, k) => {
    const prev = k > 0 ? dated[k - 1].i : -1;
    const next = k + 1 < dated.length ? dated[k + 1].i : lines.length;
    const above: number[] = [];
    for (let j = i - 1; j > prev && above.length < 2 && isHeaderLine(lines[j]); j--) above.push(j);
    const below: number[] = [];
    for (let j = i + 1; j < next && below.length < 2 && isHeaderLine(lines[j]); j++) below.push(j);
    const rest = lines[i].replace(range.raw, '  ');
    const near = [rest, ...above.map((j) => lines[j])];
    let best = '';
    let bestScore = 0;
    for (const group of [near, below.map((j) => lines[j])]) {
      for (const line of group) {
        const segs = segments(line);
        for (const seg of segs) {
          const s = titleScore(seg);
          if (s > bestScore) {
            // "Founder's Office – Associate": keep every role-word segment of the line together
            const roles = segs.filter(hasRoleWord);
            best = hasRoleWord(seg) && roles.length > 1 ? roles.join(' \u2013 ') : seg;
            bestScore = s;
          }
        }
      }
      if (bestScore) break;
    }
    if (!best) best = near.flatMap(segments)[0] || below.map((j) => lines[j]).flatMap(segments)[0] || '';
    const header = [...near, ...below.map((j) => lines[j])].join(' ');
    if (skipEducation && EDU_RE.test(header) && !hasRoleWord(best)) return;
    heads.push({ first: above.length ? Math.min(...above) : i, i, range, title: best.slice(0, 120), header });
  });
  return heads.map((h, k) => {
    const stop = k + 1 < heads.length ? heads[k + 1].first : lines.length;
    const { start, end, ongoing } = h.range;
    return {
      title: h.title,
      text: lines.slice(h.first, stop).join('\n'),
      start,
      end,
      ongoing,
      months: end - start + 1,
      monthsAgo: Math.max(0, now - end),
    };
  });
}

/** Longest believable single entry (months). */
const MAX_ENTRY_MONTHS = 40 * 12;

/** Months covered by the entries, overlaps counted once. Entries over 40 years long or starting after
 * `now` are ignored. */
export function totalMonths(entries: readonly Pick<Entry, 'start' | 'end'>[], now = Infinity): number {
  const spans = entries
    .filter((e) => e.end >= e.start && e.end - e.start + 1 <= MAX_ENTRY_MONTHS && e.start <= now)
    .map((e) => [e.start, Math.min(e.end, now)] as [number, number])
    .sort((a, b) => a[0] - b[0]);
  let total = 0;
  let cur: [number, number] | null = null;
  for (const [s, e] of spans) {
    if (cur && s <= cur[1] + 1) cur[1] = Math.max(cur[1], e);
    else {
      if (cur) total += cur[1] - cur[0] + 1;
      cur = [s, e];
    }
  }
  if (cur) total += cur[1] - cur[0] + 1;
  return total;
}

/** Dated entries of a resume: from the experience section, or from the whole document (education
 * excluded) when there is no experience section or it has no dates. */
export function resumeEntries(sections: Sections, fullText: string, now: number): Entry[] {
  const fromSection = sections.experience ? experienceEntries(sections.experience, now) : [];
  if (fromSection.length) return fromSection;
  return experienceEntries(fullText, now, true);
}
