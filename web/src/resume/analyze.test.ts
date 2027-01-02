/** Resume analyzer: parsing and scoring mechanics against an inline mini-lexicon, plus fixture accuracy
 * and speed against the real lexicon (skipped until shared/resume_lexicon.json exists). */
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import type { Level } from '../profile/types';
import { analyzeResume } from './analyze';
import type { Lexicon } from './lexicon';
import { experienceEntries, headingMap, monthIndex, normalizeText, parseDates, resumeEntries, splitSections, totalMonths } from './parse';

const NOW_DATE = new Date(2027, 0, 15);
const NOW = monthIndex(NOW_DATE);
const M = (y: number, m: number) => y * 12 + (m - 1);

const LEX: Lexicon = {
  version: 1,
  families: {
    product: {
      titles: { 'product manager': 1, 'senior product manager': 1, 'product owner': 0.8, product: 0.6 },
      skills: { roadmap: 1, prd: 1, jira: 0.5 },
      phrases: { 'product strategy': 1, 'user research': 0.5 },
      negative: ['product designer'],
    },
    design: {
      titles: { 'product designer': 1, designer: 0.8, 'ux designer': 1 },
      skills: { figma: 1.5, 'user research': 1, prototyping: 1 },
    },
    engineering: {
      titles: { 'software engineer': 1, engineer: 0.6, sde: 0.9, developer: 0.8 },
      skills: { python: 1, java: 1, sql: 0.5, kubernetes: 1.5, react: 1, go: 1, docker: 1, aws: 1, redis: 1, kafka: 1, graphql: 1, typescript: 1, rust: 1, scala: 1, terraform: 1 },
      negative: ['sales engineer'],
    },
    data_ml: {
      titles: { 'data analyst': 1, 'data scientist': 1, analyst: 0.6 },
      skills: { sql: 1, tableau: 1, python: 0.5 },
    },
    finance: {
      titles: { 'chief financial officer': 1, cfo: 1 },
      quals: { 'chartered accountant': 3, ca: 2 },
    },
    sales_bd: { titles: { 'account executive': 1, 'sales engineer': 0.8 }, skills: { quota: 1 } },
  },
  levels: {
    intern: ['intern', 'trainee'],
    entry: ['associate', 'junior', 'i'],
    mid: ['ii'],
    senior: ['senior', 'iii', 'sr'],
    lead: ['lead', 'principal', 'staff'],
    director: ['director', 'head', 'vp', 'chief', 'cfo'],
  },
  sectors: { fintech: ['payments', 'lending', 'upi', 'fintech'], saas: ['b2b saas', 'saas', 'arr'] },
  sections: { experience: ['where i have worked'] },
};

const run = (text: string, lexicon: Lexicon = LEX) => analyzeResume(text, { now: NOW_DATE, lexicon });

describe('normalizeText', () => {
  it('cleans dashes, bullets, ligatures and spaces but keeps lines', () => {
    const t = normalizeText('Jan 2021 — Present\r\n●  Led the ﬁrst  launch\n\n\n\nCo‑founder');
    expect(t).toBe('Jan 2021 – Present\n• Led the first launch\n\nCo-founder');
  });
});

describe('parseDates', () => {
  const one = (s: string) => {
    const r = parseDates(s, NOW);
    expect(r, s).toHaveLength(1);
    return [r[0].start, r[0].end, r[0].ongoing];
  };
  it('reads common range formats', () => {
    expect(one('Jan 2021 – Present')).toEqual([M(2021, 1), NOW, true]);
    expect(one('January 2021 - Mar 2023')).toEqual([M(2021, 1), M(2023, 3), false]);
    expect(one('2019-22')).toEqual([M(2019, 6), M(2022, 6), false]);
    expect(one('2019 – 2022')).toEqual([M(2019, 6), M(2022, 6), false]);
    expect(one('03/2018 – 06/2020')).toEqual([M(2018, 3), M(2020, 6), false]);
    expect(one("Mar'19 - Jun'21")).toEqual([M(2019, 3), M(2021, 6), false]);
    expect(one('2020 - till date')).toEqual([M(2020, 6), NOW, true]);
    expect(one('Aug 2022 - current')).toEqual([M(2022, 8), NOW, true]);
    expect(one('Sept 2023 to now')).toEqual([M(2023, 9), NOW, true]);
    expect(one('Senior PM | Razorpay | Jan 2021 – Present')).toEqual([M(2021, 1), NOW, true]);
    expect(one('Since March 2024')).toEqual([M(2024, 3), NOW, true]);
  });
  it('ignores phone numbers, reversed and impossible ranges', () => {
    expect(parseDates('+91 98765 43210', NOW)).toEqual([]);
    expect(parseDates('2015 - 2014', NOW)).toEqual([]);
    expect(parseDates('1890 - 1899', NOW)).toEqual([]);
    expect(parseDates('13/2018 - 06/2020', NOW)).toEqual([]);
  });
});

describe('splitSections', () => {
  it('splits on heading variants in any case, with colons, and lexicon variants', () => {
    const s = splitSections(
      ['Asha Rao', 'Bengaluru | asha@example.com', 'PROFESSIONAL SUMMARY', 'Product manager.', 'Where I have worked:', 'PM at X', 'Skills:', 'SQL, Figma', 'Education', 'B.Tech', 'Hobbies', 'Chess'].join('\n'),
      headingMap(LEX.sections),
    );
    expect(s.header).toBe('Asha Rao\nBengaluru | asha@example.com');
    expect(s.summary).toBe('Product manager.');
    expect(s.experience).toBe('PM at X');
    expect(s.skills).toBe('SQL, Figma');
    expect(s.education).toBe('B.Tech');
    expect(s.other).toBe('Chess');
  });
  it('does not treat a long line as a heading', () => {
    const s = splitSections('Intro\nExperience building payment systems at scale for merchants\nmore');
    expect(s.experience).toBe('');
  });
});

describe('experienceEntries', () => {
  it('handles the title | company | dates layout', () => {
    const e = experienceEntries('Senior PM | Razorpay | Jan 2021 – Present\n• Shipped UPI autopay\nPM | Swiggy | Jun 2018 – Dec 2020\n• Ran growth', NOW);
    expect(e.map((x) => x.title)).toEqual(['Senior PM', 'PM']);
    expect(e[0].text).toContain('UPI autopay');
    expect(e[1].months).toBe(31);
    expect(e[1].monthsAgo).toBe(NOW - M(2020, 12));
    expect(e[0].monthsAgo).toBe(0);
  });
  it('handles company — title on the line above the dates', () => {
    const e = experienceEntries('Razorpay — Senior Product Manager\nJan 2021 - Present\n• Did things', NOW);
    expect(e[0].title).toBe('Senior Product Manager');
    expect(e[0].text.split('\n')[0]).toBe('Razorpay – Senior Product Manager'); // dashes normalised
  });
  it('handles title line then company line, and company line then title line', () => {
    const a = experienceEntries('Product Designer\nCred, Bengaluru\nMar 2022 – Present\n• Designed rewards', NOW);
    expect(a[0].title).toBe('Product Designer');
    const b = experienceEntries('Flipkart\nData Analyst\n2019 - 2022\n• Dashboards', NOW);
    expect(b[0].title).toBe('Data Analyst');
  });
  it('uses the lines below when the date line stands alone', () => {
    const e = experienceEntries('• previous bullet\nJul 2020 – Present\nSoftware Engineer, Zerodha\n• Built Kite', NOW);
    expect(e[0].title).toBe('Software Engineer, Zerodha');
  });
  it('falls back to the whole document and skips education there', () => {
    const text = 'Riya Sen\nB.Tech, XYZ Institute of Technology 2014 - 2018\nSoftware Engineer | Acme | Jul 2018 - Present\n• APIs';
    const e = resumeEntries(splitSections(text), normalizeText(text), NOW);
    expect(e).toHaveLength(1);
    expect(e[0].title).toBe('Software Engineer');
  });
});

describe('totalMonths', () => {
  it('counts overlaps once and drops absurd entries', () => {
    const e = [
      { start: M(2018, 1), end: M(2019, 12) },
      { start: M(2019, 6), end: M(2020, 12) },
      { start: M(2022, 1), end: M(2022, 12) },
      { start: M(1950, 1), end: M(2020, 1) },
      { start: M(2030, 1), end: M(2031, 1) },
    ];
    expect(totalMonths(e, NOW)).toBe(36 + 12);
    expect(totalMonths([], NOW)).toBe(0);
  });
});

const PM_RESUME = `Asha Rao
Senior Product Manager | Bengaluru | asha.rao@example.com | +91 98765 43210
SUMMARY
Product leader focused on payments and lending for B2B SaaS teams.
EXPERIENCE
Senior Product Manager | Razorpay | Jan 2023 – Present
• Owned the payments roadmap and wrote PRDs for UPI autopay
• Set product strategy with engineering and design
Product Manager | Cred | Jan 2021 – Dec 2022
• Ran user research; worked in Jira
SKILLS
Roadmap, PRD, SQL, Figma
EDUCATION
MBA, IIM Lucknow`;

describe('analyzeResume scoring', () => {
  it('scores held titles by recency and duration', () => {
    const r = run('EXPERIENCE\nSoftware Engineer | A | Jan 2023 - Present\nSoftware Engineer | B | Jan 2019 - Dec 2020\n');
    const eng = r.allFamilies.find((f) => f.id === 'engineering')!;
    // current: 49 months -> 10 x 1 x 1 x 1; older: 24 months, ended 73 months ago -> 10 x 0.5 x 1.0
    expect(eng.evidence[0]).toEqual({ term: 'software engineer', where: 'title', points: 15 });
    expect(eng.score).toBe(15);
  });
  it('prefers the longest title term and hides the terms inside it', () => {
    const r = run('EXPERIENCE\nProduct Designer | Cred | Jan 2022 - Present\n• Worked closely with product on the product roadmap\nSKILLS\nFigma, prototyping');
    expect(r.families[0].id).toBe('design');
    const design = r.allFamilies.find((f) => f.id === 'design')!;
    expect(design.evidence.find((e) => e.where === 'title')!.term).toBe('product designer');
    expect(design.evidence.some((e) => e.term === 'designer')).toBe(false);
    // product collects only body terms, and the negative "product designer" title (-15) sinks it
    expect(r.allFamilies.find((f) => f.id === 'product')).toBeUndefined();
  });
  it('gives headline titles, boosts the skills section and caps skills', () => {
    const r = run(PM_RESUME);
    expect(r.families[0].id).toBe('product');
    expect(r.families[0].confidence).toBe('high');
    const p = r.families[0].evidence;
    expect(p.find((e) => e.term === 'roadmap')).toEqual({ term: 'roadmap', where: 'skills', points: 1.2 });
    expect(p.find((e) => e.term === 'product strategy')?.where).toBe('body');
    const many = run('SKILLS\npython java kubernetes react go docker aws redis kafka graphql typescript rust scala terraform');
    expect(many.allFamilies.find((f) => f.id === 'engineering')!.score).toBe(12);
  });
  it('counts quals and negative body terms once', () => {
    const r = run('Chartered Accountant (CA)\nEXPERIENCE\nCFO | Acme | 2015 - Present\nWorked with a sales engineer; sales engineer again');
    const fin = r.allFamilies.find((f) => f.id === 'finance')!;
    expect(fin.evidence.filter((e) => e.where === 'quals').map((e) => e.term).sort()).toEqual(['ca', 'chartered accountant']);
    expect(r.allFamilies.find((f) => f.id === 'engineering')).toBeUndefined();
  });
  it('suggests families above 35% of the top and 4 points, max 5', () => {
    const r = run(PM_RESUME);
    const top = r.families[0].score;
    for (const f of r.families) expect(f.score >= 0.35 * top && f.score >= 4).toBe(true);
    for (const f of r.allFamilies.filter((x) => !r.families.includes(x))) expect(f.score < 0.35 * top || f.score < 4).toBe(true);
    expect(r.families.length).toBeLessThanOrEqual(5);
  });
  it('ignores whom a role reports to', () => {
    const lex: Lexicon = { ...LEX, families: { ...LEX.families, founders_office: { titles: { 'chief of staff': 1 } }, general_management: { titles: { ceo: 1 } } } };
    const r = run('EXPERIENCE\nChief of Staff to the CEO | Acme | Jan 2024 - Present', lex);
    expect(r.allFamilies.map((f) => f.id)).toEqual(['founders_office']);
  });
  it('returns nothing useful for empty text or an empty lexicon', () => {
    const r = analyzeResume('', { now: NOW_DATE, lexicon: { version: 1, families: {}, levels: {}, sectors: {}, sections: {} } });
    expect(r.families).toEqual([]);
    expect(r.levels).toEqual(['intern', 'entry']);
    expect(r.chars).toBe(0);
  });
});

describe('analyzeResume levels, cities, sectors, skills', () => {
  it('reads level from the current title and years', () => {
    const r = run(PM_RESUME);
    expect(r.years).toBe(6.1); // Jan 2021 to Jan 2027 inclusive
    expect(r.currentTitle).toBe('Senior Product Manager');
    expect(r.levels).toEqual(['senior', 'lead']);
    expect(r.levelReason).toBe('6.1 years; current title “Senior Product Manager”');
  });
  it('accepts roman numerals only after an IC word', () => {
    expect(run('EXPERIENCE\nSDE II | Flipkart | Jan 2023 - Present').levels).toEqual(['mid', 'senior']);
    expect(run('EXPERIENCE\nSDE | Flipkart | Jan 2023 - Present\n• Shipped Phase II').levels).toEqual(['mid', 'senior']);
  });
  it('moves one step toward the years level when they are far apart', () => {
    // "Associate" (entry) with 10 years (lead): 3 steps apart -> one step up to mid
    expect(run('EXPERIENCE\nAssociate | Bank | Jan 2017 - Present').levels).toEqual(['mid', 'senior']);
    expect(run('EXPERIENCE\nCFO | Acme | 2008 - Present').levels).toEqual(['director']);
  });
  it('treats students and interns as intern', () => {
    expect(run('Final year B.Tech student\nEDUCATION\nIIT Delhi 2023 - 2027').levels).toEqual(['intern', 'entry']);
    expect(run('EXPERIENCE\nSoftware Engineering Intern | Acme | May 2026 - Jul 2026').levels).toEqual(['intern', 'entry']);
  });
  it('finds cities in the header first, then recent roles', () => {
    const r = run('Asha\nMumbai | a@example.com\nEXPERIENCE\nPM | X, Gurugram | Jan 2023 - Present\nPM | Y, Chennai | 2015 - 2016\nPM | Z, Pune | 2012 - 2014');
    expect(r.cities).toEqual([
      { label: 'Mumbai', evidence: 'contact details' },
      { label: 'Delhi NCR', evidence: 'recent role' },
      { label: 'Chennai', evidence: 'recent role' },
    ]);
  });
  it('ranks sectors and finds vocabulary skills', () => {
    const r = run(PM_RESUME);
    expect(r.sectors[0].id).toBe('fintech');
    expect(r.sectors[0].evidence).toContain('payments');
    expect(r.sectors.map((s) => s.id)).toContain('saas');
    expect(r.skills).toEqual(expect.arrayContaining(['roadmap', 'sql', 'figma']));
  });
});

// ---------- fixtures against the real lexicon ----------

const FIXTURES = new URL('./fixtures/', import.meta.url);
/** RESUME_LEXICON=/path/to/draft.json runs the fixture checks against a draft lexicon. */
const REAL_LEXICON = process.env.RESUME_LEXICON || new URL('../../../shared/resume_lexicon.json', import.meta.url);

interface Expected {
  /** top family id, or ids any of which may be top */
  family: string | string[];
  /** ids that must be among the suggested families */
  alsoIn?: string[];
  /** levels that must be suggested */
  levels?: Level[];
  /** city labels that must be found */
  cities?: string[];
}

const expected = JSON.parse(readFileSync(new URL('expected.json', FIXTURES), 'utf8')) as Record<string, Expected>;

describe('fixtures', () => {
  it('has an expectation for every fixture', () => {
    const files = readdirSync(FIXTURES).filter((f) => f.endsWith('.txt')).sort();
    expect(files).toEqual(Object.keys(expected).sort());
  });
  it('parses every fixture into dated entries', () => {
    for (const file of Object.keys(expected)) {
      const r = analyzeResume(readFileSync(new URL(file, FIXTURES), 'utf8'), { now: NOW_DATE, lexicon: LEX });
      expect(r.chars, file).toBeGreaterThan(300);
      if (!file.startsWith('student')) expect(r.years, file).toBeGreaterThan(0);
    }
  });
});

describe.skipIf(!existsSync(REAL_LEXICON))('fixtures with the real lexicon', () => {
  const lexicon = () => JSON.parse(readFileSync(REAL_LEXICON, 'utf8')) as Lexicon;
  for (const [file, exp] of Object.entries(expected)) {
    it(file, () => {
      const r = analyzeResume(readFileSync(new URL(file, FIXTURES), 'utf8'), { now: NOW_DATE, lexicon: lexicon() });
      const ids = r.families.map((f) => f.id);
      const tops = Array.isArray(exp.family) ? exp.family : [exp.family];
      const detail = `${file}: ${r.allFamilies.map((f) => `${f.id}=${f.score}`).join(' ')}`;
      expect(tops, detail).toContain(ids[0]);
      for (const id of exp.alsoIn || []) expect(ids, detail).toContain(id);
      for (const l of exp.levels || []) expect(r.levels, `${file}: ${r.levelReason}`).toContain(l);
      for (const c of exp.cities || []) expect(r.cities.map((x) => x.label), file).toContain(c);
    });
  }
  it('is fast: the longest fixture 20 times in under a second', () => {
    const lex = lexicon();
    const texts = Object.keys(expected).map((f) => readFileSync(new URL(f, FIXTURES), 'utf8'));
    const longest = texts.reduce((a, b) => (b.length > a.length ? b : a));
    analyzeResume(longest, { now: NOW_DATE, lexicon: lex }); // compile once
    const t0 = performance.now();
    for (let i = 0; i < 20; i++) analyzeResume(longest, { now: NOW_DATE, lexicon: lex });
    expect(performance.now() - t0).toBeLessThan(1000);
  });
});

describe('speed with a synthetic 4,000-term lexicon', () => {
  it('analyses a 10k-character resume 20 times in under a second', () => {
    const words = 'alpha beta gamma delta omega sigma kappa lambda theta zeta'.split(' ');
    const terms = (f: number, n: number) => Object.fromEntries(Array.from({ length: n }, (_, i) => [`${words[i % 10]} ${words[(i + f) % 10]}${i}`, 1]));
    const families: Lexicon['families'] = { ...LEX.families };
    for (let f = 0; f < 14; f++) families[`fam${f}`] = { titles: terms(f, 40), skills: terms(f + 1, 150), phrases: terms(f + 2, 80), quals: terms(f + 3, 10), negative: Object.keys(terms(f + 4, 10)) };
    const lex: Lexicon = { ...LEX, families };
    const big = (PM_RESUME + '\n').repeat(Math.ceil(10000 / PM_RESUME.length));
    run(big, lex); // compile once
    const t0 = performance.now();
    for (let i = 0; i < 20; i++) run(big, lex);
    expect(performance.now() - t0).toBeLessThan(1000);
  });
});
