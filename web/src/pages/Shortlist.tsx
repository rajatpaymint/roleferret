import type { FunctionComponent } from 'preact';
import { useState } from 'preact/hooks';
import { NO_KEY_HINT, NO_PROFILE_HINT, useAi } from '../ai/config';
import type { DraftModalProps } from '../components/DraftModal';
import { JobCard } from '../components/JobCard';
import { StoreNotice } from '../components/StoreNotice';
import type { JobRecord } from '../data/types';
import { familyLabel } from '../profile/library';
import { useSmart } from '../state/smart';
import { restoreJob, setStatus, useJobs, type JobState } from '../state/store';

let Modal: FunctionComponent<DraftModalProps> | null = null;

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
  const smartById = useSmart();
  const [undo, setUndo] = useState<Undo | null>(null);
  const { hasKey, hasProfileDoc } = useAi();
  const [drafting, setDrafting] = useState<string | null>(null);
  const [loadError, setLoadError] = useState('');
  const draftHint = !hasKey ? NO_KEY_HINT : !hasProfileDoc ? NO_PROFILE_HINT : '';

  const openDraft = (id: string) => {
    setLoadError('');
    if (Modal) return setDrafting(id);
    import('../components/DraftModal').then(
      (m) => {
        Modal = m.default;
        setDrafting(id);
      },
      () => setLoadError("The draft view didn't load. Check your connection and try again."),
    );
  };
  const draftJob = drafting ? jobs[drafting] : undefined;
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
          <p class="sub">
            {ready ? `${items.length} saved` : 'Loading…'}
            {draftHint && <> · AI drafting: {draftHint.toLowerCase()}.</>}
          </p>
        </div>
        <a class="btn" href="#/tracker">Tracker →</a>
      </div>
      <StoreNotice />
      {loadError && (
        <div class="notice err" role="alert">
          {loadError}
        </div>
      )}
      {Modal && drafting && draftJob && (
        <Modal
          id={drafting}
          rec={draftJob.snapshot || placeholder(drafting, draftJob)}
          draft={draftJob.draft}
          onClose={() => setDrafting(null)}
        />
      )}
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
          aiNote={smartById[id]?.note}
          chips={
            <>
              {!s.snapshot && <span class="chip">No longer listed</span>}
              {s.draft && <span class="chip drafted">Drafted ✓</span>}
            </>
          }
        >
          <button type="button" class="primary" onClick={() => setStatus(id, 'applied')}>
            Mark applied
          </button>
          {s.draft ? (
            <button type="button" onClick={() => openDraft(id)}>
              View draft
            </button>
          ) : (
            <button
              type="button"
              disabled={!!draftHint}
              title={draftHint || undefined}
              aria-label={draftHint ? `Draft (${draftHint})` : undefined}
              onClick={() => openDraft(id)}
            >
              ✎ Draft
            </button>
          )}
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
