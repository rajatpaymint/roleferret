import { scoreClass } from '../util';

/** Conic score gauge (flat; no 3D). A missing or non-numeric score shows as a dash. */
export function ScoreGauge({ score, small }: { score: number; small?: boolean }) {
  const ok = Number.isFinite(score);
  const s = ok ? Math.max(0, Math.min(100, Math.round(score))) : 0;
  return (
    <div
      class={'score ' + scoreClass(s) + (small ? ' sm' : '')}
      style={{ '--p': String(s) } as Record<string, string>}
      role="img"
      aria-label={ok ? `Match score ${s} of 100` : 'No match score'}
    >
      <span aria-hidden="true">{ok ? s : '–'}</span>
    </div>
  );
}
