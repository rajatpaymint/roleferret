import { JobCard } from '../components/JobCard';
import { familyLabel } from '../profile/library';
import { setStatus, useJobs } from '../state/store';

const DRAFT_HINT = 'Add an AI key in Settings to unlock';

export default function Shortlist() {
  const { jobs, ready } = useJobs();
  const items = Object.entries(jobs)
    .filter(([, s]) => s.status === 'shortlisted' && s.snapshot)
    .sort((a, b) => (b[1].score ?? 0) - (a[1].score ?? 0));

  return (
    <section>
      <div class="page-head">
        <div>
          <h2>Shortlist</h2>
          <p class="sub">{ready ? `${items.length} saved` : 'Loading…'} · AI drafting: {DRAFT_HINT.toLowerCase()}.</p>
        </div>
        <a class="btn" href="#/tracker">Tracker →</a>
      </div>
      {ready && !items.length && (
        <div class="panel empty">
          <b>Nothing shortlisted yet</b>
          <p>Star jobs in your inbox and they'll wait for you here.</p>
          <a class="btn primary" href="#/inbox">Go to inbox</a>
        </div>
      )}
      {items.map(([id, s]) => (
        <JobCard key={id} rec={s.snapshot!} score={s.score} familyLabel={s.family ? familyLabel(s.family) : undefined} reason={s.reason}>
          <button type="button" class="primary" onClick={() => setStatus(id, 'applied')}>
            Mark applied
          </button>
          <button type="button" disabled title={DRAFT_HINT} aria-label={`Draft (${DRAFT_HINT})`}>
            ✎ Draft
          </button>
          <button type="button" class="ghost" onClick={() => setStatus(id, 'new')}>
            Back to inbox
          </button>
          <button type="button" class="ghost" onClick={() => setStatus(id, 'hidden')}>
            Hide
          </button>
        </JobCard>
      ))}
    </section>
  );
}
