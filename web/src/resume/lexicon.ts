/**
 * The resume keyword lexicon (shared/resume_lexicon.json) and its type. The default is loaded with an
 * eager `import.meta.glob`, so the build and the tests still work while the file does not exist yet
 * (the analyzer then finds nothing). Once the file is always present this can become a plain
 * `import lexiconJson from '../../../shared/resume_lexicon.json'`.
 */
import type { Level } from '../profile/types';

export type Weighted = Record<string, number>;

export interface LexiconFamily {
  /** job titles held, weight 0.6-1.0 */
  titles?: Weighted;
  /** skills, weight 0.5 / 1.0 / 1.5 */
  skills?: Weighted;
  /** phrases, weight 0.5-1.5 */
  phrases?: Weighted;
  /** qualifications (degrees, certifications), weight 2-3 */
  quals?: Weighted;
  /** terms that argue against the family */
  negative?: string[];
}

export type SectionName = 'summary' | 'experience' | 'skills' | 'education' | 'certifications' | 'projects';

export interface Lexicon {
  version: number;
  families: Record<string, LexiconFamily>;
  levels: Partial<Record<Level, string[]>>;
  sectors: Record<string, string[]>;
  sections: Partial<Record<SectionName, string[]>>;
}

export const EMPTY_LEXICON: Lexicon = { version: 1, families: {}, levels: {}, sectors: {}, sections: {} };

const found = import.meta.glob<Lexicon>('../../../shared/resume_lexicon.json', { eager: true, import: 'default' });

/** The bundled lexicon, or an empty one when shared/resume_lexicon.json is missing. */
export const DEFAULT_LEXICON: Lexicon = Object.values(found)[0] ?? EMPTY_LEXICON;
