import type { JobRecord } from '../data/types';
import { familyLabel } from '../profile/library';
import { lnorm, REMOTE_TERMS } from '../score/geo';
import { Matcher, tnorm } from '../score/text';

/** Job types, matched on the title (and, for remote, the remote flag or the location), independent of the
 * role family. Any selected type matches. */
export type JobType = 'remote' | 'consult' | 'advisor';

export const JOB_TYPES: [JobType, string, string][] = [
  ['remote', '🌍', 'Remote'],
  ['consult', '💼', 'Consultant / contract'],
  ['advisor', '🧭', 'Advisor'],
];

/** Word-start prefixes, like the consulting_advisory family's title terms ("consult" also matches consultant
 * and consulting, "freelanc" freelance and freelancer, "contract" contractor). */
const startsWord = (prefixes: string[]) => new RegExp('(?<![a-z0-9])(?:' + prefixes.join('|') + ')');
const CONSULT_RE = startsWord(['consult', 'freelanc', 'contract', 'part-time', 'part time', 'fractional', 'interim']);
const ADVISOR_RE = startsWord(['advisor', 'adviser', 'advisory', 'mentor']);
const REMOTE_LOC = new Matcher(REMOTE_TERMS, lnorm);
const REMOTE_TITLE = new Matcher(['remote', 'work from home', 'wfh']);

export function hasJobType(rec: JobRecord, type: JobType): boolean {
  const title = tnorm(rec.t);
  if (type === 'consult') return CONSULT_RE.test(title);
  if (type === 'advisor') return ADVISOR_RE.test(title);
  return rec.r === 1 || REMOTE_TITLE.any(title) || REMOTE_LOC.any(lnorm(rec.l));
}

/** True when the record is any of the selected types (or none are selected). */
export function matchesTypes(rec: JobRecord, types: readonly JobType[]): boolean {
  return !types.length || types.some((t) => hasJobType(rec, t));
}

export interface FilterState {
  /** free text matched against title and company */
  q: string;
  /** one company, matched exactly (case-insensitive) */
  company: string;
  family: string;
  min: number;
  /** '' India + remote, 'any' anywhere (no region restriction), or one region */
  region: '' | 'any' | 'in' | 'rm';
  loc: string;
  source: '' | 'v' | 'c' | 'e';
  newToday: boolean;
  types: JobType[];
}

export const NO_FILTERS: FilterState = { q: '', company: '', family: '', min: 0, region: '', loc: '', source: '', newToday: false, types: [] };

/** The cleared filters for a profile: region "Anywhere" when the profile has no location preference. */
export function defaultFilters(anywhere?: boolean): FilterState {
  return anywhere ? { ...NO_FILTERS, region: 'any' } : NO_FILTERS;
}

const QUICK: [string, Partial<FilterState>][] = [
  ['Top 80+', { min: 80 }],
  ['Strong 70+', { min: 70 }],
  ['India 60+', { region: 'in', min: 60 }],
  ['Remote', { types: ['remote'] }],
  ['Consultant / Advisor', { types: ['consult', 'advisor'] }],
  ['VC boards', { source: 'v' }],
  ['New today', { newToday: true }],
];

function same(a: unknown, b: unknown): boolean {
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && [...a].sort().join() === [...b].sort().join();
  return a === b;
}

function matches(f: FilterState, patch: Partial<FilterState>): boolean {
  return (Object.keys(patch) as (keyof FilterState)[]).every((k) => same(f[k], patch[k]));
}

export function filtersActive(f: FilterState, defaults: FilterState): boolean {
  return (Object.keys(defaults) as (keyof FilterState)[]).some((k) => !same(f[k], defaults[k]));
}

export function Filters({
  value,
  families,
  onChange,
  defaults = NO_FILTERS,
  hasEmail = false,
}: {
  value: FilterState;
  families: string[];
  onChange: (f: FilterState) => void;
  /** what Clear and an untoggled quick chip go back to */
  defaults?: FilterState;
  /** show the "Email alerts" source option (the visitor imported email jobs) */
  hasEmail?: boolean;
}) {
  const set = (patch: Partial<FilterState>) => onChange({ ...value, ...patch });
  const quick = (patch: Partial<FilterState>) => {
    if (matches(value, patch)) {
      const reset: Partial<FilterState> = {};
      for (const k of Object.keys(patch) as (keyof FilterState)[]) (reset as Record<string, unknown>)[k] = defaults[k];
      set(reset);
    } else set(patch);
  };
  const active = filtersActive(value, defaults);
  const toggleType = (t: JobType) => set({ types: value.types.includes(t) ? value.types.filter((x) => x !== t) : [...value.types, t] });
  return (
    <>
      <div class="filters" role="search">
        <input
          class="q"
          type="search"
          placeholder="Search title or company"
          aria-label="Search title or company"
          value={value.q}
          onInput={(e) => set({ q: (e.target as HTMLInputElement).value })}
        />
        <input
          class="q"
          type="search"
          placeholder="Location, e.g. Pune"
          aria-label="Filter by location"
          value={value.loc}
          onInput={(e) => set({ loc: (e.target as HTMLInputElement).value })}
        />
        {families.length > 1 && (
          <select aria-label="Role" value={value.family} onChange={(e) => set({ family: (e.target as HTMLSelectElement).value })}>
            <option value="">All roles</option>
            {families.map((id) => (
              <option key={id} value={id}>
                {familyLabel(id)}
              </option>
            ))}
          </select>
        )}
        <select aria-label="Region" value={value.region} onChange={(e) => set({ region: (e.target as HTMLSelectElement).value as FilterState['region'] })}>
          <option value="any">Anywhere</option>
          <option value="">India + remote</option>
          <option value="in">India</option>
          <option value="rm">Remote</option>
        </select>
        <select aria-label="Source" value={value.source} onChange={(e) => set({ source: (e.target as HTMLSelectElement).value as FilterState['source'] })}>
          <option value="">All sources</option>
          <option value="v">VC portfolio boards</option>
          <option value="c">Company boards</option>
          {hasEmail && <option value="e">Email alerts</option>}
        </select>
        <label class="check min">
          Min
          <input
            type="number"
            min={0}
            max={100}
            step={5}
            aria-label="Minimum score"
            value={value.min}
            onInput={(e) => set({ min: Math.max(0, Math.min(100, Number((e.target as HTMLInputElement).value) || 0)) })}
          />
        </label>
        <label class="check">
          <input type="checkbox" checked={value.newToday} onChange={(e) => set({ newToday: (e.target as HTMLInputElement).checked })} />
          New today
        </label>
        {active && (
          <button type="button" class="ghost" onClick={() => onChange(defaults)}>
            Clear
          </button>
        )}
      </div>
      {value.company && (
        <div class="types">
          <span class="lbl">Company</span>
          <button type="button" class="chip-link on" aria-label={`Remove company filter ${value.company}`} onClick={() => set({ company: '' })}>
            {value.company} ×
          </button>
        </div>
      )}
      <div class="types" role="group" aria-label="Job type">
        <span class="lbl">Job type</span>
        {JOB_TYPES.map(([id, icon, label]) => {
          const on = value.types.includes(id);
          return (
            <button key={id} type="button" class={'chip-link' + (on ? ' on' : '')} aria-pressed={on} onClick={() => toggleType(id)}>
              <span aria-hidden="true">{icon}</span> {label}
            </button>
          );
        })}
      </div>
      <div class="quick">
        {QUICK.map(([label, patch]) => {
          const on = matches(value, patch);
          return (
            <button key={label} type="button" class={'chip-link' + (on ? ' on' : '')} aria-pressed={on} onClick={() => quick(patch)}>
              {label}
            </button>
          );
        })}
      </div>
    </>
  );
}
