/** The visitor's interest profile (spec §3.1). Stored in localStorage `rf.profile` (Task 10). */
export type Level = 'intern' | 'entry' | 'mid' | 'senior' | 'lead' | 'director';
export const LEVELS: Level[] = ['intern', 'entry', 'mid', 'senior', 'lead', 'director'];

export interface Profile {
  /** role family ids from shared/families.json, 1-5 */
  families: string[];
  /** Advanced: replacement title terms per family id */
  titleTermOverrides: Record<string, string[]>;
  /** wanted seniority levels; empty means any */
  seniority: Level[];
  /** Indian city labels (see score/geo.ts CITY_ALIASES) or free text */
  cities: string[];
  remoteIndia: boolean;
  globalRemote: boolean;
  relocate: boolean;
  /** 1 = India first, 0 = no preference */
  indiaFirst: number;
  /** sector ids from shared/families.json `sectors` */
  sectors: string[];
  neverTitles: string[];
  neverCompanies: string[];
  /** Optional portal rule: individual-contributor engineering titles (engineer, developer, sde, scientist
   * without a leadership word) are hidden, except founding ones, which score as ICs. Default off. */
  leadershipOnly?: boolean;
  createdAt: string;
}
