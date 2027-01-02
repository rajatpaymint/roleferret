/** Golden fixtures: 6 hand-written records x 2 profiles. Asserts ordering and exclusions, not exact numbers. */
import { describe, expect, it } from 'vitest';
import type { JobRecord } from '../data/types';
import type { Profile } from '../profile/types';
import { companyKey } from './text';
import { compileProfile, scoreAll, scoreRecord, titleLevel, VOCAB } from './scorer';

function fids(...terms: string[]): number[] {
  return terms.map((t) => {
    const id = VOCAB.indexOf(t);
    if (id < 0) throw new Error(`not in vocab: ${t}`);
    return id;
  });
}

function rec(i: string, t: string, c: string, l: string, f: number[], extra: Partial<JobRecord> = {}): JobRecord {
  return { i, t, c, l, r: 0, u: `https://example.com/${i}`, s: 'c', v: null, g: 'in', f, x: '', d: '2026-12-25', ...extra };
}

const R1 = rec('r1', 'Head of Product', 'Paylane', 'Bengaluru, India',
  fids('roadmap', 'product strategy', 'fintech', 'lending', '0 to 1', 'ownership'));
const R2 = rec('r2', 'Chief of Staff to the CEO', 'Northwind', 'Mumbai',
  fids("founder's office", 'okrs', 'startup'), { s: 'v', v: 'Example Ventures' });
const R3 = rec('r3', 'Senior Backend Engineer', 'Cloudloom', 'Remote (Worldwide)',
  fids('python', 'kubernetes', 'distributed systems', 'ownership', 'low latency'), { r: 1, g: 'rm' });
const R4 = rec('r4', 'Software Engineer', 'Acme Technologies Pvt. Ltd.', 'Bengaluru',
  fids('java', 'aws', 'mysql', 'docker'));
const R5 = rec('r5', 'Senior Product Manager', 'Stackbay', 'Remote - United States',
  fids('roadmap', 'metrics', 'b2b saas'), { r: 1, g: 'rm' });
const R6 = rec('r6', 'Backend Engineering Intern', 'Tinkerly', 'Pune', fids('python', 'node.js'));
const RECORDS = [R1, R2, R3, R4, R5, R6];

const base: Profile = {
  v: 1, families: [], titleTermOverrides: {}, seniority: [], cities: [], remoteIndia: false, globalRemote: false,
  relocate: false, indiaFirst: 1, sectors: [], neverTitles: [], neverCompanies: [], createdAt: '2026-12-25',
};

/** A Bengaluru product leader open to founder's-office roles, India first, into fintech. */
const PRODUCT_LEAD: Profile = {
  ...base, families: ['product', 'founders_office'], seniority: ['senior', 'lead', 'director'],
  cities: ['Bengaluru'], indiaFirst: 1, sectors: ['fintech'],
};

/** A mid/senior engineer who wants global remote work and never wants Acme or internships. */
const REMOTE_ENGINEER: Profile = {
  ...base, families: ['engineering'], seniority: ['mid', 'senior'], globalRemote: true, remoteOnly: true, indiaFirst: 0,
  neverCompanies: ['ACME'], neverTitles: ['intern'],
};

const order = (p: Profile) => scoreAll(RECORDS, p).map((r) => r.i);

describe('scorer golden fixtures', () => {
  it('ranks a product leader profile', () => {
    expect(order(PRODUCT_LEAD)).toEqual(['r1', 'r2', 'r5']); // engineering roles do not match at all
    const [top] = scoreAll(RECORDS, PRODUCT_LEAD);
    expect(top.family).toBe('product');
    expect(top.score).toBeGreaterThanOrEqual(75);
    expect(top.reason).toMatch(/^Product · .*fintech.* · asks: .* · Bengaluru$/);
  });

  it('applies the VC-board boost for founders-office profiles', () => {
    const cp = compileProfile(PRODUCT_LEAD);
    const vc = scoreRecord(R2, cp)!;
    const plain = scoreRecord({ ...R2, s: 'c', v: null }, cp)!;
    expect(vc.score - plain.score).toBe(3);
    expect(vc.reason).toMatch(/VC portfolio$/);
    expect(vc.family).toBe('founders_office');
  });

  it('ranks a remote engineer profile and applies never-show exclusions', () => {
    expect(order(REMOTE_ENGINEER)).toEqual(['r3']);
    // Without the exclusions: remote senior role > onsite India role (remote-only seeker) > internship.
    expect(order({ ...REMOTE_ENGINEER, neverCompanies: [], neverTitles: [] })).toEqual(['r3', 'r4', 'r6']);
  });

  it('drops titles hit by the family exclude_terms', () => {
    const cp = compileProfile({ ...REMOTE_ENGINEER, neverCompanies: [] });
    expect(scoreRecord({ ...R4, t: 'Sales Engineer' }, cp)).toBeNull();
    expect(scoreRecord(R4, cp)).not.toBeNull();
  });

  it('ranks levels outside the selection lower but never removes them', () => {
    const cp = compileProfile({ ...PRODUCT_LEAD, seniority: ['director'] });
    const head = scoreRecord(R1, cp)!;
    const pm = scoreRecord({ ...R1, t: 'Product Manager' }, cp)!;
    expect(pm).not.toBeNull();
    expect(head.score).toBeGreaterThan(pm.score);
  });

  it('normalises company names and title levels', () => {
    expect(companyKey('Acme Technologies Pvt. Ltd.')).toBe(companyKey('ACME'));
    expect(companyKey('The Company')).toBe('thecompany');
    expect(titleLevel('senior product manager')[0]).toBe('senior');
    expect(titleLevel('product manager')[0]).toBe('mid');
    expect(titleLevel('engineering manager')[0]).toBe('lead');
    expect(titleLevel('associate director product')[0]).toBe('director');
    expect(titleLevel('backend engineering intern')[0]).toBe('intern');
  });

  it('ranks on-site India roles lower only for remote-only profiles', () => {
    const anywhere = { ...REMOTE_ENGINEER, remoteOnly: false, neverCompanies: [], neverTitles: [] };
    const onsite = scoreRecord(R4, compileProfile(anywhere))!;
    const remoteOnly = scoreRecord(R4, compileProfile({ ...anywhere, remoteOnly: true }))!;
    expect(onsite.score - remoteOnly.score).toBe(10); // location factor 1.0 vs 0.5 of 20
  });

  it('ignores prototype keys in sectors, cities and overrides', () => {
    const odd = {
      ...PRODUCT_LEAD,
      sectors: ['__proto__', 'constructor', 'toString', 'fintech'],
      cities: ['constructor', '__proto__', 'hasOwnProperty', 'Bengaluru'],
      titleTermOverrides: JSON.parse('{"__proto__": ["x"], "constructor": ["y"]}'),
    } as Profile;
    expect(() => compileProfile(odd)).not.toThrow();
    expect(order(odd)).toEqual(order(PRODUCT_LEAD));
  });

  it('matches consulting and advisory titles, but not sales consultants, and scores any place fully for "anywhere"', () => {
    const recs = [
      rec('c1', 'Fractional CFO', 'Ledgerly', 'Remote (Worldwide)', fids('fundraising', 'startup'), { r: 1, g: 'rm' }),
      rec('c2', 'Startup Advisor', 'Seedhouse', 'Mumbai', fids('operator experience')),
      rec('c3', 'Sales Consultant', 'Carmart', 'Pune', fids('closing')),
      rec('c4', 'Customer Service Advisor', 'Callify', 'Noida', []),
    ];
    const consult: Profile = { ...base, families: ['consulting_advisory'] };
    const res = scoreAll(recs, consult);
    expect(res.map((r) => r.i).sort()).toEqual(['c1', 'c2']);
    expect(res.every((r) => r.family === 'consulting_advisory')).toBe(true);
    const abroad = (p: Profile) => scoreAll(recs, p).find((r) => r.i === 'c1')!.score;
    expect(abroad({ ...consult, anywhere: true }) - abroad(consult)).toBeGreaterThanOrEqual(15); // location 0.2 -> 1.0 of 20
  });
});

describe('resume fit (profile.skills)', () => {
  const eng: Profile = { ...base, families: ['engineering'], cities: ['Bengaluru'] };
  const filler = Array.from({ length: 20 }, (_, k) => rec(`f${k}`, 'Software Engineer', 'Filler', 'Bengaluru', fids('java')));
  const records = [R3, R4, ...filler];

  it('ranks the job that shares the rare resume skills higher and says why', () => {
    const plain = scoreAll(records, eng);
    const fit = scoreAll(records, { ...eng, skills: ['kubernetes', 'distributed systems', 'java'] });
    const s = (rs: typeof fit, i: string) => rs.find((r) => r.i === i)!;
    expect(s(fit, 'r3').score - s(fit, 'r4').score).toBeGreaterThan(s(plain, 'r3').score - s(plain, 'r4').score);
    expect(s(fit, 'r3').reason).toContain('your skills: kubernetes');
    expect(s(fit, 'f0').reason).not.toContain('your skills'); // java is in >25% of records: too common to count
  });

  it('scores exactly as before without skills', () => {
    expect(scoreAll(records, { ...eng, skills: [] })).toEqual(scoreAll(records, eng));
  });
});
