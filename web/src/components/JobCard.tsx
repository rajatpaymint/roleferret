/**
 * Company-first job card. Every piece of job data is rendered as text (Preact escapes it); the title links
 * to the posting only when the URL is http(s).
 */
import type { ComponentChildren } from 'preact';
import type { JobRecord } from '../data/types';
import { hue, monogram, safeUrl } from '../util';
import { ScoreGauge } from './ScoreGauge';

const SENDER_LABEL: Record<string, string> = { linkedin: 'LinkedIn', iimjobs: 'iimjobs', wellfound: 'Wellfound' };

export interface JobCardProps {
  rec: JobRecord;
  score?: number;
  familyLabel?: string;
  reason?: string;
  /** AI smart-check note */
  aiNote?: string;
  isNew?: boolean;
  /** extra chips, e.g. a status */
  chips?: ComponentChildren;
  /** action buttons, shown under the gauge */
  children?: ComponentChildren;
}

export function JobCard({ rec, score, familyLabel, reason, aiNote, isNew, chips, children }: JobCardProps) {
  const url = safeUrl(rec.u);
  const h = hue(rec.c);
  return (
    <article class="card" style={{ '--h': String(h) } as Record<string, string>}>
      <div class="logo" aria-hidden="true">{monogram(rec.c)}</div>
      <div class="body">
        <div class="company">
          <span class="dot" aria-hidden="true" />
          {rec.c || 'Unknown company'}
        </div>
        <div class="title">
          {url ? (
            <a href={url} target="_blank" rel="noopener noreferrer nofollow">
              {rec.t}
            </a>
          ) : (
            rec.t
          )}
        </div>
        <div class="chips">
          {familyLabel && <span class="chip track">{familyLabel}</span>}
          {rec.l && <span class="chip" title={rec.l}>{rec.l}</span>}
          {rec.r === 1 && !/remote/i.test(rec.l) && <span class="chip">Remote</span>}
          {rec.s === 'v' && <span class="chip src-vc">VC portfolio</span>}
          {rec.s === 'e' && (
            <span class="chip src-email" title={rec.v ? `From your ${SENDER_LABEL[rec.v] || rec.v} alert email` : 'From your alert email'}>
              ✉ Email alert
            </span>
          )}
          {isNew && <span class="chip new">New today</span>}
          {chips}
        </div>
        {rec.x && <div class="snippet">{rec.x}</div>}
        {rec.s === 'v' && rec.v && <div class="via meta">via {rec.v} portfolio</div>}
        {reason && <div class="reason">{reason}</div>}
        {aiNote && <div class="ai-note">AI: {aiNote}</div>}
      </div>
      <div class="side">
        {score !== undefined && <ScoreGauge score={score} />}
        {children && <div class="actions">{children}</div>}
      </div>
    </article>
  );
}
