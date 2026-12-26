import { useState } from 'preact/hooks';
import { JobCard } from '../components/JobCard';
import { StoreNotice } from '../components/StoreNotice';
import type { JobRecord } from '../data/types';
import { familyLabel } from '../profile/library';
import { restoreJob, setStatus, useJobs, type JobState } from '../state/store';

const DRAFT_HINT = 'Add an AI key in Settings to unlock';

interface Undo {
  id: string;
  label: string;
  prev: JobState | undefined;
}

/** A stand-in record for a shortlisted job saved without a snapshot (it rendered from id, score and reason). */
function placeholder(id: string, s: JobState): JobRecord {
  return { i: id, t: s.label || 'Saved job', c: '', l: '', r: 0, u: '', s: 'c', v: null, g: 'in', f: [], x: '', d: '' };
}

export default function Shortlist() {
  const { jobs, ready } = useJobs();
  const [undo, setUndo] = useState<Undo | null>(null);
  const items = Object.entries(jobs)
    .filter(([, s]) => s.status === 'shortlisted')
    .sort((a, b) => (b[1].score ?? 0) - (a[1].score ?? 0));

  const hide = (id: string, s: JobState) => {
    const prev = setStatus(id, 'hidden');
    setUndo({ id, label: `Hid ${s.snapshot?.c || 'job'}`, prev });
  };

  return (
    <section>
      <div class="page-head">
        <div>
          <h2>Shortlist</h2>
          <p class="sub">{ready ? `${items.length} saved` : 'Loading…'} · AI drafting: {DRAFT_HINT.toLowerCase()}.</p>
        </div>
        <a class="btn" href="#/tracker">Tracker →</a>
      </div>
      <StoreNotice />
      {undo && (
        <div class="notice ok row" role="status">
          <span>{undo.label}</span>
          <span class="spacer" />
          <button
            type="button"
            onClick={() => {
              restoreJob(undo.id, undo.prev);
              setUndo(null);
            }}
          >
            Undo
          </button>
          <button type="button" class="ghost icon" aria-label="Dismiss" onClick={() => setUndo(null)}>
            ×
          </button>
        </div>
      )}
      {ready && !items.length && (
        <div class="panel empty">
          <b>Nothing shortlisted yet</b>
          <p>Star jobs in your inbox and they'll wait for you here.</p>
          <a class="btn primary" href="#/inbox">Go to inbox</a>
        </div>
      )}
      {items.map(([id, s]) => (
        <JobCard
          key={id}
          rec={s.snapshot || placeholder(id, s)}
          score={s.score}
          familyLabel={s.family ? familyLabel(s.family) : undefined}
          reason={s.reason}
          chips={!s.snapshot && <span class="chip">No longer listed</span>}
        >
          <button type="button" class="primary" onClick={() => setStatus(id, 'applied')}>
            Mark applied
          </button>
          <button type="button" disabled title={DRAFT_HINT} aria-label={`Draft (${DRAFT_HINT})`}>
            ✎ Draft
          </button>
          <button type="button" class="ghost" onClick={() => setStatus(id, 'new')}>
            Back to inbox
          </button>
          <button type="button" class="ghost" onClick={() => hide(id, s)}>
            Hide
          </button>
        </JobCard>
      ))}
    </section>
  );
}
