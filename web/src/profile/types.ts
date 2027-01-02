/** The visitor's interest profile (spec §3.1). Stored in localStorage `rf.profile` (Task 10). */
export type Level = 'intern' | 'entry' | 'mid' | 'senior' | 'lead' | 'director';
export const LEVELS: Level[] = ['intern', 'entry', 'mid', 'senior', 'lead', 'director'];

export const PROFILE_VERSION = 1;

export interface Profile {
  /** profile format version (PROFILE_VERSION) */
  v: number;
  /** role family ids from shared/families.json, 1-5 */
  families: string[];
  /** Advanced: replacement title terms per family id */
  titleTermOverrides: Record<string, string[]>;
  /** wanted seniority levels; empty means any */
  seniority: Level[];
  /** Indian city labels (see score/geo.ts CITY_ALIASES) or free text */
  cities: string[];
  remoteIndia: boolean;
  /** only remote roles wanted: on-site India roles rank lower */
  remoteOnly?: boolean;
  globalRemote: boolean;
  relocate: boolean;
  /** no location preference: every location earns the full location score and both shards load.
   * Optional (older v1 profiles lack it); default false. */
  anywhere?: boolean;
  /** 1 = India first, 0 = no preference */
  indiaFirst: number;
  /** sector ids from shared/families.json `sectors` */
  sectors: string[];
  neverTitles: string[];
  neverCompanies: string[];
  /** Optional rule: individual-contributor engineering titles (engineer, developer, sde, scientist
   * without a leadership word) are hidden, except founding ones, which score as ICs. Default off. */
  leadershipOnly?: boolean;
  /** shared/vocab.json skill terms read from the visitor's resume (never the resume itself); jobs whose
   * description mentions them earn the resume-fit points. Optional; empty or absent = no resume fit. */
  skills?: string[];
  createdAt: string;
}
