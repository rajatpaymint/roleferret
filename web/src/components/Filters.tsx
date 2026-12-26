import { familyLabel } from '../profile/library';

export interface FilterState {
  family: string;
  min: number;
  region: '' | 'in' | 'rm';
  loc: string;
  source: '' | 'v' | 'c' | 'e';
  newToday: boolean;
}

export const NO_FILTERS: FilterState = { family: '', min: 0, region: '', loc: '', source: '', newToday: false };

const QUICK: [string, Partial<FilterState>][] = [
  ['Top 80+', { min: 80 }],
  ['Strong 70+', { min: 70 }],
  ['India 60+', { region: 'in', min: 60 }],
  ['VC boards', { source: 'v' }],
  ['New today', { newToday: true }],
];

function matches(f: FilterState, patch: Partial<FilterState>): boolean {
  return (Object.keys(patch) as (keyof FilterState)[]).every((k) => f[k] === patch[k]);
}

export function Filters({
  value,
  families,
  onChange,
  hasEmail = false,
}: {
  value: FilterState;
  families: string[];
  onChange: (f: FilterState) => void;
  /** show the "Email alerts" source option (the visitor imported email jobs) */
  hasEmail?: boolean;
}) {
  const set = (patch: Partial<FilterState>) => onChange({ ...value, ...patch });
  const quick = (patch: Partial<FilterState>) => {
    if (matches(value, patch)) {
      const reset: Partial<FilterState> = {};
      for (const k of Object.keys(patch) as (keyof FilterState)[]) (reset as Record<string, unknown>)[k] = NO_FILTERS[k];
      set(reset);
    } else set(patch);
  };
  const active = JSON.stringify(value) !== JSON.stringify(NO_FILTERS);
  return (
    <>
      <div class="filters" role="search">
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
          <button type="button" class="ghost" onClick={() => onChange(NO_FILTERS)}>
            Clear
          </button>
        )}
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
