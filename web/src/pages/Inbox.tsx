import { useEffect, useMemo, useState } from 'preact/hooks';
import { Filters, NO_FILTERS, type FilterState } from '../components/Filters';
import { JobCard } from '../components/JobCard';
import { StoreNotice } from '../components/StoreNotice';
import { loadManifest, loadRecords, shardsFor, updatedLabel, vocabOutdated, type Loaded } from '../data/load';
import type { JobRecord } from '../data/types';
import { familyLabel } from '../profile/library';
import { saveProfile, useProfile } from '../profile/storage';
import { scoreInWorker } from '../score/client';
import type { ScoreResult } from '../score/scorer';
import { restoreJob, setStatus, useJobs, type JobState, type Status } from '../state/store';

const PAGE = 50;
const MANIFEST_MAX_AGE = 60 * 60 * 1000;
// Filters and page survive navigating away and back within a visit.
let lastFilters: FilterState = NO_FILTERS;
let lastPage = 0;

interface Undo {
  id: string;
  label: string;
  prev: JobState | undefined;
}

export default function Inbox() {
  const profile = useProfile();
  const { jobs, ready } = useJobs();
  const [data, setData] = useState<Loaded | null>(null);
  const [error, setError] = useState('');
  const [scoreError, setScoreError] = useState('');
  const [results, setResults] = useState<ScoreResult[] | null>(null);
  const [ms, setMs] = useState(0);
  const [filters, setFilters] = useState<FilterState>(lastFilters);
  const [page, setPage] = useState(lastPage);
  const [undo, setUndo] = useState<Undo | null>(null);
  const [attempt, setAttempt] = useState(0);

  const shardKey = profile ? shardsFor(profile).join(',') : '';
  useEffect(() => {
    if (!profile) return;
    let live = true;
    setError('');
    loadRecords(shardsFor(profile))
      .then((d) => live && setData(d))
      .catch((e) => live && setError(String(e?.message || e)));
    return () => void (live = false);
  }, [shardKey, attempt]);

  useEffect(() => {
    if (!profile || !data) return;
    let live = true;
    setScoreError('');
    scoreInWorker(profile, data.parts).then(
      (r) => {
        if (!live) return;
        setResults(r.results);
        setMs(r.ms);
      },
      (e) => live && setScoreError(String(e?.message || e)),
    );
    return () => void (live = false);
  }, [profile, data]);

  // Back on a tab left open for a while: pick up a newer data run.
  useEffect(() => {
    if (!data) return;
    const onVisible = () => {
      if (document.visibilityState !== 'visible') return;
      loadManifest(MANIFEST_MAX_AGE).then(
        (m) => m.generated_at !== data.manifest.generated_at && setAttempt((n) => n + 1),
        () => undefined,
      );
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [data]);

  const byId = useMemo(() => {
    const m = new Map<string, JobRecord>();
    for (const r of data?.records || []) m.set(r.i, r);
    return m;
  }, [data]);

  const visible = useMemo(() => {
    if (!results || !data) return [];
    const loc = filters.loc.trim().toLowerCase();
    return results.filter((s) => {
      const st = jobs[s.i]?.status;
      if (st && st !== 'new') return false;
      const r = byId.get(s.i);
      if (!r) return false;
      if (s.score < filters.min) return false;
      if (filters.family && s.family !== filters.family) return false;
      if (filters.region && r.g !== filters.region) return false;
      if (filters.source && r.s !== filters.source) return false;
      if (filters.newToday && r.d !== data.today) return false;
      if (loc && !r.l.toLowerCase().includes(loc)) return false;
      return true;
    });
  }, [results, data, byId, jobs, filters]);

  const pages = Math.max(1, Math.ceil(visible.length / PAGE));
  const cur = Math.min(page, pages - 1);
  const slice = visible.slice(cur * PAGE, cur * PAGE + PAGE);

  const changeFilters = (f: FilterState) => {
    lastFilters = f;
    lastPage = 0;
    setFilters(f);
    setPage(0);
  };
  const goPage = (n: number) => {
    lastPage = n;
    setPage(n);
    window.scrollTo(0, 0);
  };
  const act = (s: ScoreResult, rec: JobRecord, status: Status, verb: string) => {
    const prev = setStatus(s.i, status, { rec, score: s.score, family: s.family, reason: s.reason });
    setUndo({ id: s.i, label: `${verb} ${rec.c}`, prev });
  };

  if (!profile)
    return (
      <section>
        <h2>Inbox</h2>
        <div class="panel empty">
          <b>Tell us what you're looking for</b>
          <p>Pick a few roles and places, and your inbox fills with jobs ranked for you.</p>
          <a class="btn primary" href="#/setup">Set up your interests</a>
        </div>
      </section>
    );

  return (
    <section>
      <div class="page-head">
        <div>
          <h2>Inbox</h2>
          <p class="sub">
            {results ? `${visible.length.toLocaleString()} jobs ranked for you` : error ? '' : 'Loading today’s jobs…'}
            {data && <span class="meta"> · {updatedLabel(data.manifest.generated_at)}</span>}
            {results && <span class="meta"> · scored in {ms} ms</span>}
          </p>
        </div>
        <a class="btn" href="#/setup">Edit interests</a>
      </div>

      <StoreNotice />

      <Filters value={filters} families={profile.families} onChange={changeFilters} />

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

      {data && vocabOutdated(data.manifest) && (
        <div class="notice row" role="status">
          <span>RoleFerret was updated, reload to see the latest.</span>
          <span class="spacer" />
          <button type="button" onClick={() => location.reload()}>Reload</button>
        </div>
      )}

      {data?.notes.map((n) => (
        <div key={n} class="notice" role="status">
          {n}
        </div>
      ))}

      {error && (
        <div class="panel empty">
          <b>Couldn't load today's jobs</b>
          <p class="err">{error}</p>
          <button type="button" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
        </div>
      )}

      {!error && scoreError && (
        <div class="panel empty">
          <b>Couldn't rank your jobs</b>
          <p class="err">{scoreError}</p>
          <p>Your saved profile may be damaged. Try again, or reset it and set it up again.</p>
          <div class="row">
            <button type="button" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
            <a class="btn" href="#/setup" onClick={() => saveProfile(null)}>Reset profile</a>
          </div>
        </div>
      )}

      {!error && !scoreError && (!results || !ready) && <div class="empty" aria-busy="true">Ranking jobs for you…</div>}

      {results && ready && !visible.length && (
        <div class="panel empty">
          <b>No jobs match</b>
          {JSON.stringify(filters) !== JSON.stringify(NO_FILTERS) ? (
            <p>
              Try fewer filters. <button type="button" class="ghost" onClick={() => changeFilters(NO_FILTERS)}>Clear filters</button>
            </p>
          ) : (
            <p>
              Try more roles or places in <a href="#/setup">your interests</a>.
            </p>
          )}
        </div>
      )}

      {results &&
        ready &&
        slice.map((s) => {
          const rec = byId.get(s.i)!;
          return (
            <JobCard key={s.i} rec={rec} score={s.score} familyLabel={familyLabel(s.family)} reason={s.reason} isNew={rec.d === data!.today}>
              <button type="button" class="primary" onClick={() => act(s, rec, 'shortlisted', 'Shortlisted')}>
                ★ Shortlist
              </button>
              <button type="button" class="ghost" onClick={() => act(s, rec, 'hidden', 'Hid')}>
                Hide
              </button>
            </JobCard>
          );
        })}

      {results && ready && pages > 1 && (
        <div class="pager">
          <button type="button" disabled={cur === 0} onClick={() => goPage(cur - 1)}>
            ← Prev
          </button>
          <span class="meta">
            Page {cur + 1} of {pages}
          </span>
          <button type="button" disabled={cur >= pages - 1} onClick={() => goPage(cur + 1)}>
            Next →
          </button>
        </div>
      )}
    </section>
  );
}
