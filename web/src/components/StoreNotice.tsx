import { dismissNotice, useJobs } from '../state/store';

/** A storage problem (saved jobs unreadable, a failed write), shown once until dismissed. */
export function StoreNotice() {
  const { notice } = useJobs();
  if (!notice) return null;
  return (
    <div class="notice err row" role="alert">
      <span>{notice}</span>
      <span class="spacer" />
      <button type="button" class="ghost icon" aria-label="Dismiss" onClick={dismissNotice}>
        ×
      </button>
    </div>
  );
}
