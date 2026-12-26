/** Backup import sanitisation: hostile or damaged jobState and profile values come out clean. */
import { describe, expect, it } from 'vitest';
import { sanitizeProfile } from '../profile/storage';
import { sanitizeJobs } from './store';

describe('import sanitisation', () => {
  it('cleans an imported jobState', () => {
    const raw = JSON.parse(`{
      "__proto__": {"status": "applied", "history": []},
      "constructor": {"status": "applied", "history": []},
      "prototype": {"status": "applied", "history": []},
      "a": {"status": "applied", "score": "71", "family": 5, "reason": {"x": 1}, "notes": "hi", "followUp": null,
            "history": [{"s": "applied", "at": "2026-12-25"}, {"s": "bogus", "at": "x"}, {"s": "offer", "at": 3}, null],
            "snapshot": {"i": "a", "t": "PM", "c": "Acme", "l": 7, "r": "1", "f": [1, "2", 3.5, -1, 4], "s": "v", "g": "zz"}},
      "b": {"status": "applied", "history": [], "score": "NaN", "snapshot": {"t": 1}},
      "c": {"status": "lost", "history": []},
      "d": "nope"
    }`);
    const jobs = sanitizeJobs(raw);
    expect(Object.keys(jobs).sort()).toEqual(['a', 'b']);
    expect(Object.getPrototypeOf(jobs)).toBe(Object.prototype);
    const a = jobs.a;
    expect(a.history).toEqual([{ s: 'applied', at: '2026-12-25' }]);
    expect(a.score).toBe(71);
    expect(a.family).toBe('5');
    expect(a.reason).toBeUndefined();
    expect(a.notes).toBe('hi');
    expect(a.followUp).toBeUndefined();
    expect(a.snapshot).toMatchObject({ t: 'PM', c: 'Acme', l: '7', r: 0, f: [1, 4], s: 'v', g: 'in', u: '', x: '', v: null });
    expect(jobs.b.score).toBeUndefined();
    expect(jobs.b.snapshot).toBeUndefined();
    expect(sanitizeJobs([1, 2])).toEqual({});
    expect(sanitizeJobs(null)).toEqual({});
  });

  it('keeps only known families, sectors and string cities in a profile', () => {
    const p = sanitizeProfile({
      families: ['product', 'retired_family', '__proto__', 'product', 7],
      titleTermOverrides: JSON.parse('{"product": ["pm"], "retired_family": ["x"], "__proto__": ["y"]}'),
      sectors: ['fintech', 'constructor', '__proto__'],
      cities: ['Pune', 5, { x: 1 }],
      seniority: ['senior', 'emperor'],
      indiaFirst: 'abc',
    })!;
    expect(p.v).toBe(1);
    expect(p.families).toEqual(['product']);
    expect(p.titleTermOverrides).toEqual({ product: ['pm'] });
    expect(p.sectors).toEqual(['fintech']);
    expect(p.cities).toEqual(['Pune']);
    expect(p.seniority).toEqual(['senior']);
    expect(p.indiaFirst).toBe(1);
    expect(sanitizeProfile({ families: ['retired_family'] })).toBeNull();
    expect(sanitizeProfile(null)).toBeNull();
  });
});
