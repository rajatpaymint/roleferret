import { describe, expect, it } from 'vitest';
import { applyTruthCheck } from './truth';
import type { Draft } from './types';

const draft: Draft = {
  resume: {
    name: 'Sample Person',
    tagline: 'Award-winning engineering leader',
    summary: 'Engineering leader for payments. Grew a team to 18 engineers. Holds a PhD from Example University.',
    sections: [
      {
        heading: 'Experience',
        bullets: ['Head of Engineering, Example Fintech (2021–2025).', 'Cut payment failures by 32%.', 'Won the National Engineering Award in 2024.'],
      },
      { heading: 'Awards', bullets: ['Engineer of the Year, 2023'] },
    ],
  },
  cover: {
    paragraphs: [
      'Dear Hiring Team,',
      'I built a team of 18 engineers. I also won the National Engineering Award in 2024. I enjoy hard problems.',
      'Sincerely,\nSample Person',
    ],
  },
};

describe('applyTruthCheck', () => {
  it('removes flagged bullets, sentences and the tagline, and keeps everything else', () => {
    const { draft: out, removed } = applyTruthCheck(draft, [
      'Won the National Engineering Award in 2024',
      'Engineer of the Year, 2023.',
      'Holds a PhD from Example University.',
      'award-winning engineering leader',
      'a', // too short to act on
    ]);
    expect(out.resume.tagline).toBe('');
    expect(out.resume.summary).toBe('Engineering leader for payments. Grew a team to 18 engineers.');
    expect(out.resume.sections).toEqual([
      { heading: 'Experience', bullets: ['Head of Engineering, Example Fintech (2021–2025).', 'Cut payment failures by 32%.'] },
    ]);
    expect(out.cover.paragraphs).toEqual(['Dear Hiring Team,', 'I built a team of 18 engineers. I enjoy hard problems.', 'Sincerely,\nSample Person']);
    expect(removed).toHaveLength(5);
    expect(draft.resume.sections[0].bullets).toHaveLength(3); // input untouched
  });

  it('returns the draft unchanged when nothing is flagged', () => {
    const { draft: out, removed } = applyTruthCheck(draft, []);
    expect(out).toEqual(draft);
    expect(removed).toEqual([]);
  });
});
