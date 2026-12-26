/**
 * Dev-only mock provider, active with `?mockai=1` on the dev server or in a build made with VITE_MOCKAI=1.
 * Returns canned JSON for each task so the AI flows can be exercised without a key or network.
 * `?mockai=401`, `?mockai=429` and `?mockai=net` simulate a bad key, rate limiting and a network failure.
 */
import { AiError, type CompleteRequest, type CompleteResult } from './providers';

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

const PROFILE_DOC = `# Sample Person

## Roles
- **Head of Engineering, Example Fintech** (2021–2025): built a team of 18 engineers; cut payment failures by 32%.
- **Senior Engineer, Example Payments** (2017–2021): led the UPI integration used by 2M users.

## Skills
TypeScript, Python, payments, team building, hiring.

## Education
B.Tech, Computer Science.`;

/** The invented bullet the mock draft includes and the mock truth check flags. */
const INVENTED = 'Won the National Engineering Award in 2024.';

function reply(req: CompleteRequest): string {
  switch (req.task) {
    case 'test':
      return 'OK';
    case 'resume':
      return (
        'Here is the profile:\n```json\n' +
        JSON.stringify({
          families: ['engineering', 'general_management', 'not_a_family'],
          seniority: ['lead', 'director', 'wizard'],
          cities: ['Bengaluru', 'remote'],
          sectors: ['fintech', 'crypto'],
          profileDoc: PROFILE_DOC,
        }) +
        '\n```'
      );
    case 'draft':
      return JSON.stringify({
        resume: {
          name: 'Sample Person',
          tagline: 'Engineering leader for payments products',
          summary: 'Engineering leader who builds payment teams and products. Grew a team to 18 engineers and cut payment failures by 32%.',
          sections: [
            {
              heading: 'Experience',
              bullets: [
                'Head of Engineering, Example Fintech (2021–2025): built a team of 18 engineers.',
                'Cut payment failures by 32% at Example Fintech.',
                'Senior Engineer, Example Payments (2017–2021): led the UPI integration used by 2M users.',
                INVENTED,
              ],
            },
            { heading: 'Skills', bullets: ['TypeScript, Python, payments, team building, hiring.'] },
            { heading: 'Education', bullets: ['B.Tech, Computer Science.'] },
          ],
        },
        cover: {
          paragraphs: [
            'Dear Hiring Team,',
            'I am writing to apply for this role. For the last four years I have led engineering at Example Fintech, where I built a team of 18 engineers and cut payment failures by 32%. I also won the National Engineering Award in 2024.',
            'Before that, at Example Payments, I led the UPI integration used by 2M users. I enjoy building calm, reliable systems and the teams that run them.',
            'I would welcome the chance to talk about how I could help your team.',
            'Sincerely,\nSample Person',
          ],
        },
      });
    case 'truth':
      return JSON.stringify({ unsupported: [INVENTED, 'I also won the National Engineering Award in 2024.'] });
    case 'smart': {
      const user = req.messages.map((m) => m.content).join('\n');
      const ids = [...user.matchAll(/"i":\s*(\d+)/g)].map((m) => Number(m[1]));
      const adjusts = [0, 0, -10, 0, -20];
      return JSON.stringify(
        ids.map((i, k) => ({
          i,
          note: adjusts[k % 5] === -20 ? 'Mock: looks like a clear mismatch with your profile.' : adjusts[k % 5] === -10 ? 'Mock: partly fits; some gaps.' : 'Mock: good fit for your experience.',
          adjust: adjusts[k % 5],
        })),
      );
    }
  }
}

export async function mockComplete(req: CompleteRequest, mode: string): Promise<CompleteResult> {
  await wait(req.task === 'test' ? 200 : 600);
  if (mode === '401') throw new AiError('auth', "Mock provider didn't accept this key (HTTP 401). Check it in Settings.");
  if (mode === '429') throw new AiError('rate', 'Mock provider is rate-limiting this key (HTTP 429). Wait a minute and try again.');
  if (mode === 'net') throw new AiError('network', "Couldn't reach Mock provider. Check your connection and try again.");
  const text = reply(req);
  const inChars = req.system.length + req.messages.reduce((n, m) => n + m.content.length, 0);
  return { text, usage: { inTokens: Math.ceil(inChars / 4), outTokens: Math.ceil(text.length / 4) }, model: 'mock' };
}
