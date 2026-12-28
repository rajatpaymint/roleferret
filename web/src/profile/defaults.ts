import { PROFILE_VERSION, type Profile } from './types';

/** Wizard city chips (see score/geo.ts CITY_ALIASES for the spellings each one matches). */
export const CITY_CHIPS = ['Bengaluru', 'Mumbai', 'Delhi NCR', 'Pune', 'Hyderabad', 'Chennai'];

export const LEVEL_LABELS: Record<string, string> = {
  intern: 'Intern',
  entry: 'Entry',
  mid: 'Mid',
  senior: 'Senior',
  lead: 'Lead / Manager',
  director: 'Director+',
};

export const SECTOR_LABELS: Record<string, string> = {
  fintech: 'Fintech',
  ai: 'AI',
  saas: 'SaaS',
  consumer: 'Consumer',
  health: 'Health',
  climate: 'Climate',
  edtech: 'Edtech',
  d2c: 'D2C',
  deeptech: 'Deeptech',
};

export const MAX_FAMILIES = 5;

export function defaultProfile(): Profile {
  return {
    v: PROFILE_VERSION,
    families: [],
    titleTermOverrides: {},
    seniority: [],
    cities: [],
    remoteIndia: false,
    remoteOnly: false,
    globalRemote: false,
    relocate: false,
    anywhere: false,
    indiaFirst: 1,
    sectors: [],
    neverTitles: [],
    neverCompanies: [],
    leadershipOnly: false,
    createdAt: new Date().toISOString(),
  };
}
