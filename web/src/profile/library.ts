/** Role-family metadata for the UI (labels, default title terms, sector ids). */
import familiesJson from '../../../shared/families.json';

export interface FamilyInfo {
  id: string;
  label: string;
  title_terms: string[];
}

const lib = familiesJson as { families: FamilyInfo[]; sectors: Record<string, string[]> };
export const FAMILY_INFO: FamilyInfo[] = lib.families.map((f) => ({ id: f.id, label: f.label, title_terms: f.title_terms }));
export const SECTOR_IDS: string[] = Object.keys(lib.sectors);
const LABELS = new Map(FAMILY_INFO.map((f) => [f.id, f.label]));

export function familyLabel(id: string): string {
  return LABELS.get(id) || id;
}
