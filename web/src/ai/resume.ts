/**
 * Resume-based setup. The file is read in the browser (pdf.js for PDF, mammoth for DOCX) and only the
 * extracted text is sent, to the provider the visitor chose. The reply is validated against the known
 * family ids, levels and sectors; anything unknown is dropped.
 */
import { CITY_CHIPS, MAX_FAMILIES } from '../profile/defaults';
import { FAMILY_INFO, SECTOR_IDS } from '../profile/library';
import { LEVELS, type Level } from '../profile/types';
import { PROFILE_DOC_MAX } from './config';
import { parseJsonReply, stringList } from './json';
import { AiError, complete } from './providers';

/** Longest resume text sent (characters); longer text is cut with a note. */
export const RESUME_MAX_CHARS = 24000;
export { extractText } from '../resume/extract';

export interface ResumeProfile {
  families: string[];
  seniority: Level[];
  cities: string[];
  sectors: string[];
  profileDoc: string;
}

const FAMILY_IDS = new Set(FAMILY_INFO.map((f) => f.id));
const SECTORS = new Set(SECTOR_IDS);

/** Keep only known ids; cities are matched to the wizard's chips where possible. */
export function validateResumeProfile(raw: unknown): ResumeProfile {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) throw new AiError('format', "The AI reply wasn't in the expected shape. Try again.");
  const o = raw as Record<string, unknown>;
  const uniq = <T,>(xs: T[]) => [...new Set(xs)];
  const families = uniq(stringList(o.families, 60).filter((f) => FAMILY_IDS.has(f))).slice(0, MAX_FAMILIES);
  const seniority = uniq(stringList(o.seniority, 20).filter((l): l is Level => (LEVELS as string[]).includes(l)));
  const sectors = uniq(stringList(o.sectors, 20).filter((s) => SECTORS.has(s)));
  const cities = uniq(
    stringList(o.cities, 40)
      .filter((c) => !/^remote$/i.test(c))
      .map((c) => CITY_CHIPS.find((chip) => chip.toLowerCase() === c.toLowerCase()) || c),
  ).slice(0, 8);
  const profileDoc = typeof o.profileDoc === 'string' ? o.profileDoc.trim().slice(0, PROFILE_DOC_MAX) : '';
  return { families, seniority, cities, sectors, profileDoc };
}

const SYSTEM = `You read a resume and return a structured profile for a job-search tool. Reply with one JSON object only, no prose:
{"families": [...], "seniority": [...], "cities": [...], "sectors": [...], "profileDoc": "..."}

- families: 1 to ${MAX_FAMILIES} role families the person is suited for, using only these ids: ${FAMILY_INFO.map((f) => `${f.id} (${f.label})`).join(', ')}.
- seniority: the levels they should target, using only: ${LEVELS.join(', ')}.
- cities: Indian cities they live in or have worked in recently (e.g. ${CITY_CHIPS.join(', ')}); [] if none.
- sectors: industries from their experience, using only: ${SECTOR_IDS.join(', ')}; [] if none fit.
- profileDoc: a markdown profile with sections "Roles" (employer, title, dates, and achievements with their exact numbers), "Skills" and "Education". Copy facts exactly; never add, round or guess employers, titles, numbers, dates or degrees. Leave out phone numbers, emails and street addresses.`;

/** Send the extracted text to the check model and return the validated profile. */
export async function profileFromResume(text: string): Promise<ResumeProfile> {
  const r = await complete({
    task: 'resume',
    system: SYSTEM,
    messages: [{ role: 'user', content: `Resume text:\n\n${text.slice(0, RESUME_MAX_CHARS)}` }],
    model: 'check',
    maxTokens: 6000,
    effort: 'low',
  });
  let parsed: unknown;
  try {
    parsed = parseJsonReply(r.text);
  } catch {
    throw new AiError('format', "The AI reply wasn't valid JSON. Try again.");
  }
  const p = validateResumeProfile(parsed);
  if (!p.families.length && !p.profileDoc) throw new AiError('format', "The AI couldn't find a usable profile in this resume.");
  return p;
}

/** Rough input+output token estimate for profileFromResume, for the cost note. */
export function resumeTokenEstimate(text: string): { inTokens: number; outTokens: number } {
  return { inTokens: Math.ceil((SYSTEM.length + Math.min(text.length, RESUME_MAX_CHARS)) / 4) + 20, outTokens: 1500 };
}
