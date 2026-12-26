/** Shapes of AI results kept in job state, with sanitisers for stored state and imported backups. Kept free
 * of network code so the store can import it. */

export interface DraftSection {
  heading: string;
  bullets: string[];
}

export interface DraftResume {
  name?: string;
  tagline: string;
  summary: string;
  sections: DraftSection[];
}

export interface Draft {
  resume: DraftResume;
  cover: { paragraphs: string[] };
  /** ISO time it was drafted */
  at?: string;
  /** bullets and sentences the truth check removed */
  removed?: string[];
  /** flags the truth check raised that couldn't be located in the draft: the visitor must review these */
  unmatched?: string[];
}

export interface Smart {
  note: string;
  adjust: 0 | -10 | -20;
}

const s = (v: unknown, max: number) => (typeof v === 'string' ? v.trim().slice(0, max) : '');
const list = (v: unknown, max: number, n: number) =>
  Array.isArray(v) ? v.map((x) => s(x, max)).filter(Boolean).slice(0, n) : [];

/** A valid Draft from anything (a model reply, stored state, a backup), or null when nothing usable is left. */
export function sanitizeDraft(raw: unknown): Draft | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const o = raw as Record<string, unknown>;
  const r = (o.resume && typeof o.resume === 'object' ? o.resume : {}) as Record<string, unknown>;
  const c = (o.cover && typeof o.cover === 'object' ? o.cover : {}) as Record<string, unknown>;
  const sections = (Array.isArray(r.sections) ? r.sections : [])
    .map((x): DraftSection | null => {
      if (!x || typeof x !== 'object') return null;
      const sec = x as Record<string, unknown>;
      const bullets = list(sec.bullets, 400, 12);
      const heading = s(sec.heading, 80);
      return heading || bullets.length ? { heading, bullets } : null;
    })
    .filter((x): x is DraftSection => !!x && x.bullets.length > 0)
    .slice(0, 8);
  const resume: DraftResume = { tagline: s(r.tagline, 200), summary: s(r.summary, 1200), sections };
  const name = s(r.name, 100);
  if (name) resume.name = name;
  const paragraphs = list(c.paragraphs, 2000, 12);
  if (!sections.length && !resume.summary && !paragraphs.length) return null;
  const out: Draft = { resume, cover: { paragraphs } };
  const at = s(o.at, 40);
  if (at) out.at = at;
  const removed = list(o.removed, 400, 40);
  if (removed.length) out.removed = removed;
  const unmatched = list(o.unmatched, 1000, 40);
  if (unmatched.length) out.unmatched = unmatched;
  return out;
}

export function sanitizeSmart(raw: unknown): Smart | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const o = raw as Record<string, unknown>;
  const note = s(o.note, 240);
  const a = Number(o.adjust);
  const adjust = a === -10 || a === -20 ? a : 0;
  return note || adjust ? { note, adjust } : null;
}
