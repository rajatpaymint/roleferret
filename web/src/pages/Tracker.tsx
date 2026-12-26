import { StoreNotice } from '../components/StoreNotice';
import { safeUrl } from '../util';
import { setStatus, STATUSES, updateJob, useJobs, type JobState, type Status } from '../state/store';

const COLUMNS: [Status, string][] = [
  ['applied', 'Applied'],
  ['interviewing', 'Interviewing'],
  ['offer', 'Offer'],
  ['rejected', 'Rejected'],
];

const LABEL: Record<Status, string> = {
  new: 'Inbox',
  shortlisted: 'Shortlisted',
  applied: 'Applied',
  interviewing: 'Interviewing',
  offer: 'Offer',
  rejected: 'Rejected',
  hidden: 'Hidden',
};

function since(s: JobState): string {
  const h = [...s.history].reverse().find((x) => x.s === s.status);
  if (!h) return '';
  const d = new Date(h.at);
  return isNaN(d.getTime()) ? '' : d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

function localToday(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function Mini({ id, s }: { id: string; s: JobState }) {
  const rec = s.snapshot;
  const url = safeUrl(rec?.u);
  const due = !!s.followUp && s.followUp <= localToday();
  return (
    <div class="mini">
      <div class="co">{rec?.c || 'Unknown company'}</div>
      <div class="t">
        {url ? (
          <a href={url} target="_blank" rel="noopener noreferrer nofollow">
            {rec?.t || 'Posting'}
          </a>
        ) : (
          rec?.t || 'Untitled role'
        )}
      </div>
      <div class="meta">
        {LABEL[s.status]} {since(s)}
        {due && <b class="err"> · follow-up due</b>}
      </div>
      <select aria-label="Status" value={s.status} onChange={(e) => setStatus(id, (e.target as HTMLSelectElement).value as Status)}>
        {STATUSES.filter((x) => x !== 'new' && x !== 'hidden').map((x) => (
          <option key={x} value={x}>
            {LABEL[x]}
          </option>
        ))}
      </select>
      <label class="meta">
        Follow up
        <input type="date" value={s.followUp || ''} onChange={(e) => updateJob(id, { followUp: (e.target as HTMLInputElement).value || undefined })} />
      </label>
      <textarea
        rows={2}
        placeholder="Notes"
        aria-label="Notes"
        value={s.notes || ''}
        onChange={(e) => updateJob(id, { notes: (e.target as HTMLTextAreaElement).value || undefined })}
      />
    </div>
  );
}

export default function Tracker() {
  const { jobs, ready } = useJobs();
  const entries = Object.entries(jobs);
  const shortlisted = entries.filter(([, s]) => s.status === 'shortlisted').length;
  return (
    <section>
      <div class="page-head">
        <div>
          <h2>Tracker</h2>
          <p class="sub">Your applications, from sent to signed. Notes save when you leave the box.</p>
        </div>
        <a class="btn" href="#/shortlist">Shortlist ({shortlisted})</a>
      </div>
      <StoreNotice />
      {!ready ? (
        <div class="empty">Loading…</div>
      ) : (
        <div class="board">
          {COLUMNS.map(([status, label]) => {
            const items = entries
              .filter(([, s]) => s.status === status)
              .sort((a, b) => (b[1].history.at(-1)?.at || '').localeCompare(a[1].history.at(-1)?.at || ''));
            return (
              <div class="col" key={status}>
                <h3>
                  {label} <span>{items.length}</span>
                </h3>
                {items.map(([id, s]) => (
                  <Mini key={id} id={id} s={s} />
                ))}
                {!items.length && <p class="meta">{status === 'applied' ? 'Mark a shortlisted job as applied.' : 'Nothing here yet.'}</p>}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
