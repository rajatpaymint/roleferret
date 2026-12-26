import { scoreClass } from '../util';

/** Conic score gauge (flat; no 3D). */
export function ScoreGauge({ score, small }: { score: number; small?: boolean }) {
  const s = Math.max(0, Math.min(100, Math.round(score)));
  return (
    <div class={'score ' + scoreClass(s) + (small ? ' sm' : '')} style={{ '--p': String(s) } as Record<string, string>} role="img" aria-label={`Match score ${s} of 100`}>
      <span aria-hidden="true">{s}</span>
    </div>
  );
}
