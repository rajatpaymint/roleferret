/** RoleFerret Mail file validation, merging and dedupe against the daily data. */
import { describe, expect, it } from 'vitest';
import type { JobRecord } from '../data/types';
import { emailOnly, mergeEmailJobs, parseEmailFile, sanitizeEmailJobs } from './emailJobs';

const rec = (over: Partial<Record<keyof JobRecord, unknown>> = {}) => ({
  i: 'a1b2c3d4e5f6', t: 'Head of Growth', c: 'Acme Robotics', l: 'Mumbai', r: 0, u: 'https://www.iimjobs.com/j/x-1',
  s: 'e', v: 'iimjobs', g: 'in', f: [3, 7], x: '', d: '2026-12-20', ...over,
});
const file = (jobs: unknown[], vocab_hash = 'h1') => ({ app: 'roleferret-mail', format: 1, generated_at: 'x', vocab_hash, jobs });

describe('email jobs', () => {
  it('rejects files that are not RoleFerret Mail format 1', () => {
    expect(() => parseEmailFile({ app: 'roleferret', format: 1, jobs: [] }, 'h1')).toThrow(/not a RoleFerret Mail file/);
    expect(() => parseEmailFile({ app: 'roleferret-mail', format: 2, jobs: [] }, 'h1')).toThrow(/format 2/);
    expect(() => parseEmailFile([], 'h1')).toThrow();
  });

  it('keeps only well-typed records with http(s) links', () => {
    const out = parseEmailFile(
      file([
        rec(),
        rec({ i: 'b1b2c3d4e5f6', u: 'javascript:alert(1)' }),
        rec({ i: 'c1b2c3d4e5f6', r: '1' }),
        rec({ i: 'd1b2c3d4e5f6', f: [1, 'x'] }),
        rec({ i: 'e1b2c3d4e5f6', v: 'naukri' }),
        rec({ i: 'not-an-id' }),
        rec({ i: 'f1b2c3d4e5f6', d: '20 Dec' }),
        rec({ i: 'a0b2c3d4e5f6', t: { x: 1 } }),
        null,
      ]),
      'h1',
    );
    expect(out.records.map((r) => r.i)).toEqual(['a1b2c3d4e5f6']);
    expect(out.skipped).toBe(8);
    expect(out.vocabMismatch).toBe(false);
  });

  it('empties skill ids when the vocabulary differs', () => {
    const out = parseEmailFile(file([rec()], 'other'), 'h1');
    expect(out.vocabMismatch).toBe(true);
    expect(out.records[0].f).toEqual([]);
  });

  it('merges, drops records older than the cutoff and hostile keys', () => {
    const cur = sanitizeEmailJobs(JSON.parse(`{"__proto__": ${JSON.stringify(rec())}, "a1b2c3d4e5f6": ${JSON.stringify(rec())},
      "b1b2c3d4e5f6": ${JSON.stringify(rec({ i: 'b1b2c3d4e5f6', d: '2026-10-01' }))}}`), '2026-11-26');
    expect(Object.keys(cur)).toEqual(['a1b2c3d4e5f6']);
    const next = mergeEmailJobs(cur, [rec({ t: 'Head of Growth II', d: '2026-12-24' }) as JobRecord, rec({ i: 'c1b2c3d4e5f6', d: '2026-11-01' }) as JobRecord], '2026-11-26');
    expect(Object.keys(next)).toEqual(['a1b2c3d4e5f6']);
    expect(next.a1b2c3d4e5f6.t).toBe('Head of Growth II');
  });

  it('prefers the daily data for the same id or the same company and title', () => {
    const email = {
      a1b2c3d4e5f6: rec() as JobRecord,
      b1b2c3d4e5f6: rec({ i: 'b1b2c3d4e5f6', t: 'Chief of Staff', c: 'Globex Fintech' }) as JobRecord,
      c1b2c3d4e5f6: rec({ i: 'c1b2c3d4e5f6', t: 'VP Strategy' }) as JobRecord,
    };
    const daily = [rec({ s: 'c', v: null }) as JobRecord, rec({ i: '999999999999', t: 'Chief of Staff!', c: 'globex  fintech', s: 'c', v: null }) as JobRecord];
    expect(emailOnly(email, daily).map((r) => r.i)).toEqual(['c1b2c3d4e5f6']);
  });
});
