/** Location vocabulary for the scorer's location factor. */

/** Wizard city chips and the spellings each one matches. */
export const CITY_ALIASES: Record<string, string[]> = {
  Bengaluru: ['bengaluru', 'bangalore', 'blr'],
  Mumbai: ['mumbai', 'bombay', 'navi mumbai', 'thane'],
  'Delhi NCR': ['delhi', 'new delhi', 'ncr', 'gurgaon', 'gurugram', 'noida', 'faridabad', 'ghaziabad'],
  Pune: ['pune'],
  Hyderabad: ['hyderabad', 'secunderabad'],
  Chennai: ['chennai', 'madras'],
};

/** A location mentioning any of these is in India. */
export const INDIA_TERMS: string[] = [
  'india', 'bharat',
  ...Object.values(CITY_ALIASES).flat().filter((c) => c !== 'blr'),
  'kolkata', 'calcutta', 'ahmedabad', 'jaipur', 'kochi', 'cochin', 'chandigarh', 'mohali', 'indore', 'bhopal',
  'coimbatore', 'thiruvananthapuram', 'trivandrum', 'lucknow', 'bhubaneswar', 'nagpur', 'surat', 'vadodara',
  'mysore', 'mysuru', 'mangalore', 'mangaluru', 'goa', 'visakhapatnam', 'vijayawada', 'kanpur', 'patna', 'ranchi',
  'guwahati', 'dehradun', 'nashik', 'madurai', 'karnataka', 'maharashtra', 'telangana', 'tamil nadu', 'kerala',
  'gujarat', 'haryana', 'uttar pradesh', 'west bengal', 'rajasthan', 'andhra pradesh', 'odisha', 'punjab',
];

export const REMOTE_TERMS: string[] = ['remote', 'anywhere', 'work from home', 'wfh', 'worldwide', 'distributed', 'fully remote'];

/** A remote role tied to one of these regions is treated as abroad, not open global remote. */
export const NON_INDIA_REGIONS: string[] = [
  'us', 'usa', 'u.s.', 'united states', 'america', 'americas', 'north america', 'europe', 'eu', 'emea', 'uk',
  'united kingdom', 'canada', 'apac', 'latam', 'australia', 'singapore', 'germany', 'dubai', 'uae', 'london',
  'dublin', 'paris', 'berlin', 'ireland', 'france', 'sweden', 'netherlands', 'amsterdam', 'spain', 'madrid',
  'lisbon', 'portugal', 'switzerland', 'zurich', 'toronto', 'new york', 'san francisco', 'seattle', 'mexico',
  'brazil', 'philippines', 'indonesia', 'japan', 'est', 'pst', 'cet',
];

/** A location naming one of these countries but not India is not India, even if it names a city that
 * exists in both (Hyderabad, Pakistan; Kochi, Japan; Punjab, Pakistan). */
export const NOT_INDIA_COUNTRIES: string[] = ['pakistan', 'japan', 'bangladesh', 'sri lanka', 'nepal'];

export const UNKNOWN_LOCATIONS = new Set(['n/a', 'na', 'tbd', '-', 'not specified', 'unknown']);

/** Location text, lowercased with separators as spaces; kept separate from title normalisation so "u.s." survives. */
const LSEP_RUN_RE = /[\s,/()|;\u00b7\u2022[\]]+/g;

export function lnorm(text: string): string {
  if (typeof text !== 'string' || !text) return '';
  if (text.includes('\u2019')) text = text.replace(/\u2019/g, "'");
  return text.toLowerCase().replace(LSEP_RUN_RE, ' ').trim();
}
