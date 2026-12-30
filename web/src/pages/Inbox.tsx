import { useEffect, useMemo, useState } from 'preact/hooks';
import { NO_KEY_HINT, NO_PROFILE_HINT, getProfileDoc, useAi } from '../ai/config';
import { defaultFilters, Filters, filtersActive, matchesTypes, type FilterState } from '../components/Filters';
import { JobCard } from '../components/JobCard';
import { StoreNotice } from '../components/StoreNotice';
import { loadManifest, loadRecords, shardsFor, updatedLabel, vocabOutdated, type Loaded } from '../data/load';
import type { JobRecord } from '../data/types';
import { FAMILY_INFO, familyLabel } from '../profile/library';
import { defaultProfile } from '../profile/defaults';
import type { Profile } from '../profile/types';
import { parseHash } from '../router';
import { CITY_ALIASES } from '../score/geo';
import { saveProfile, useProfile } from '../profile/storage';
import { scoreInWorker, warmScorer, type ShardPart } from '../score/client';
import type { ScoreResult } from '../score/scorer';
import { VOCAB_NOTE, emailOnly, importEmailJobs, parseEmailFile, useEmailJobs } from '../state/emailJobs';
import { pruneSmart, setSmart, useSmart } from '../state/smart';
import { restoreJob, setStatus, useJobs, type JobState, type Status } from '../state/store';

const PAGE = 50;
const MANIFEST_MAX_AGE = 60 * 60 * 1000;
// Filters and page survive navigating away and back within a visit.
// They are dropped when the profile's "anywhere" setting changed (it decides the default region).
let lastFilters: FilterState | null = null;
let lastAnywhere = false;
let lastPage = 0;

type SmartUi =
  | { s: 'idle' }
  | { s: 'confirm'; n: number; est: string; model: string }
  | { s: 'running'; done: number; n: number }
  | { s: 'done'; text: string }
  | { s: 'error'; text: string };

const clamp = (n: number) => Math.max(0, Math.min(100, n));

/** Without saved preferences the inbox browses every role, anywhere (nothing is saved). */
const BROWSE: Profile = { ...defaultProfile(), families: FAMILY_INFO.map((f) => f.id), anywhere: true };

/** Filters from homepage links, e.g. #/inbox?family=product&loc=Bengaluru&type=remote&company=Acme&q=pm */
function linkFilters(p: URLSearchParams, base: FilterState): FilterState | null {
  if (!['q', 'company', 'family', 'loc', 'region', 'type', 'src', 'new'].some((k) => p.has(k))) return null;
  const f: FilterState = { ...base };
  f.q = (p.get('q') || '').slice(0, 100);
  f.company = (p.get('company') || '').slice(0, 100);
  const fam = p.get('family') || '';
  f.family = FAMILY_INFO.some((x) => x.id === fam) ? fam : '';
  f.loc = (p.get('loc') || '').slice(0, 60);
  const region = p.get('region');
  if (region === 'in' || region === 'rm' || region === 'any' || region === '') f.region = region;
  f.types = p.getAll('type').filter((t): t is FilterState['types'][number] => t === 'remote' || t === 'consult' || t === 'advisor');
  const src = p.get('src');
  if (src === 'v' || src === 'c') f.source = src;
  f.newToday = p.get('new') === '1';
  return f;
}

/** The spellings a location filter matches: a city chip's aliases ("Bengaluru" also matches Bangalore), else the text. */
function locTerms(loc: string): string[] {
  const t = loc.trim().toLowerCase();
  if (!t) return [];
  const city = Object.keys(CITY_ALIASES).find((c) => c.toLowerCase() === t);
  return city ? CITY_ALIASES[city] : [t];
}

interface Undo {
  id: string;
  label: string;
  prev: JobState | undefined;
}

export default function Inbox() {
  const saved = useProfile();
  const browsing = !saved;
  const profile = saved || BROWSE;
  const { jobs, ready } = useJobs();
  const smartById = useSmart();
  const [data, setData] = useState<Loaded | null>(null);
  const [error, setError] = useState('');
  const [scoreError, setScoreError] = useState('');
  const [results, setResults] = useState<ScoreResult[] | null>(null);
  const [ms, setMs] = useState(0);
  const anywhere = !!profile?.anywhere;
  const defaults = useMemo(() => defaultFilters(anywhere), [anywhere]);
  const keep = lastAnywhere === anywhere;
  const [filters, setFilters] = useState<FilterState>(() => linkFilters(parseHash(window.location.hash).params, defaults) || (keep && lastFilters) || defaults);
  const [page, setPage] = useState(keep ? lastPage : 0);
  const [undo, setUndo] = useState<Undo | null>(null);
  const [attempt, setAttempt] = useState(0);
  const { hasKey, hasProfileDoc } = useAi();
  const [smart, setSmartUi] = useState<SmartUi>({ s: 'idle' });
  const { email, version: emailVersion } = useEmailJobs();
  const [importNote, setImportNote] = useState<{ ok: boolean; text: string; vocab?: boolean } | null>(null);
  const smartHint = !hasKey ? NO_KEY_HINT : !hasProfileDoc ? NO_PROFILE_HINT : '';

  const shardKey = profile ? shardsFor(profile).join(',') : '';
  useEffect(() => {
    if (!profile) return;
    let live = true;
    setError('');
    warmScorer();
    loadRecords(shardsFor(profile))
      .then((d) => live && setData(d))
      .catch((e) => live && setError(String(e?.message || e)));
    return () => void (live = false);
  }, [shardKey, attempt]);

  // Email jobs the daily data doesn't already have (same id, or same company + title), as one extra part.
  const emailPart = useMemo<ShardPart | null>(() => {
    if (!data) return null;
    const records = emailOnly(email, data.records);
    return records.length ? { key: `email${emailVersion}:email`, records } : null;
  }, [data, email, emailVersion]);

  useEffect(() => {
    if (!profile || !data) return;
    let live = true;
    setScoreError('');
    scoreInWorker(profile, emailPart ? [...data.parts, emailPart] : data.parts).then(
      (r) => {
        if (!live) return;
        setResults(r.results);
        setMs(r.ms);
      },
      (e) => live && setScoreError(String(e?.message || e)),
    );
    return () => void (live = false);
  }, [profile, data, emailPart]);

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
    for (const r of emailPart?.records || []) m.set(r.i, r);
    return m;
  }, [data, emailPart]);

  // Smart-check results for jobs that have left today's data are dropped.
  useEffect(() => {
    if (data && byId.size) pruneSmart(new Set(byId.keys()));
  }, [byId]);

  /** Results with smart-check adjustments applied (clamped), re-sorted when any score changed. */
  const adjusted = useMemo(() => {
    if (!results) return null;
    let changed = false;
    const out = results.map((s) => {
      const a = smartById[s.i]?.adjust;
      if (!a) return s;
      changed = true;
      return { ...s, score: clamp(s.score + a) };
    });
    return changed ? out.sort((a, b) => b.score - a.score) : out;
  }, [results, smartById]);

  const visible = useMemo(() => {
    if (!adjusted || !data) return [];
    const locs = locTerms(filters.loc);
    const q = filters.q.trim().toLowerCase();
    const company = filters.company.trim().toLowerCase();
    return adjusted.filter((s) => {
      const st = jobs[s.i]?.status;
      if (st && st !== 'new') return false;
      const r = byId.get(s.i);
      if (!r) return false;
      if (s.score < filters.min) return false;
      if (filters.family && s.family !== filters.family) return false;
      if ((filters.region === 'in' || filters.region === 'rm') && r.g !== filters.region) return false;
      if (filters.source && r.s !== filters.source) return false;
      if (filters.newToday && r.d !== data.today) return false;
      if (locs.length) {
        const l = r.l.toLowerCase();
        if (!locs.some((x) => l.includes(x))) return false;
      }
      if (company && r.c.toLowerCase() !== company) return false;
      if (q && !r.t.toLowerCase().includes(q) && !r.c.toLowerCase().includes(q)) return false;
      if (!matchesTypes(r, filters.types)) return false;
      return true;
    });
  }, [adjusted, data, byId, jobs, filters]);

  const pages = Math.max(1, Math.ceil(visible.length / PAGE));
  const cur = Math.min(page, pages - 1);
  const slice = visible.slice(cur * PAGE, cur * PAGE + PAGE);

  const changeFilters = (f: FilterState) => {
    lastFilters = f;
    lastAnywhere = anywhere;
    lastPage = 0;
    setFilters(f);
    setPage(0);
  };
  const goPage = (n: number) => {
    lastPage = n;
    lastAnywhere = anywhere;
    setPage(n);
    window.scrollTo(0, 0);
  };
  const act = (s: ScoreResult, rec: JobRecord, status: Status, verb: string) => {
    const prev = setStatus(s.i, status, { rec, score: s.score, family: s.family, reason: s.reason });
    setUndo({ id: s.i, label: `${verb} ${rec.c}`, prev });
  };

  const importEmail = async (file: File | undefined) => {
    if (!file) return;
    try {
      if (file.size > 5_000_000) throw new Error('That file is too large to be a RoleFerret Mail file.');
      let raw: unknown;
      try {
        raw = JSON.parse(await file.text());
      } catch {
        throw new Error('That file is not valid JSON.');
      }
      const parsed = parseEmailFile(raw, __VOCAB_HASH__);
      const { added, total } = await importEmailJobs(parsed.records);
      const skipped = parsed.skipped ? ` ${parsed.skipped} invalid ${parsed.skipped === 1 ? 'entry was' : 'entries were'} skipped.` : '';
      setImportNote({
        ok: true,
        text: `Imported ${added} new email ${added === 1 ? 'job' : 'jobs'} (${total} in all; older than 30 days are dropped).${skipped}`,
        vocab: parsed.vocabMismatch,
      });
    } catch (e) {
      setImportNote({ ok: false, text: `Import failed: ${e instanceof Error ? e.message : String(e)}` });
    }
  };

  const topJobs = () => visible.slice(0, 50).map((s) => ({ id: s.i, rec: byId.get(s.i)! }));

  const askSmart = async () => {
    try {
      const [{ smartCostEstimate }, { formatCost }, { loadSettings, modelsFor }] = await Promise.all([
        import('../ai/smart'),
        import('../ai/usage'),
        import('../ai/config'),
      ]);
      const top = topJobs();
      setSmartUi({ s: 'confirm', n: top.length, est: formatCost(smartCostEstimate(top.map((j) => j.rec), getProfileDoc())), model: modelsFor(loadSettings()).check });
    } catch {
      setSmartUi({ s: 'error', text: "The smart check didn't load. Check your connection and try again." });
    }
  };

  const runSmart = async () => {
    const top = topJobs();
    setSmartUi({ s: 'running', done: 0, n: top.length });
    try {
      const { smartCheck } = await import('../ai/smart');
      const n = await smartCheck(top, getProfileDoc(), (res, done) => {
        setSmart(res);
        setSmartUi({ s: 'running', done, n: top.length });
      });
      setSmartUi({ s: 'done', text: `Checked ${n} of ${top.length} jobs. Notes are on the cards; clear mismatches rank lower.` });
    } catch (e) {
      const { errorText } = await import('../ai/providers');
      setSmartUi({ s: 'error', text: errorText(e) + ' Jobs checked before this kept their notes.' });
    }
  };

  return (
    <section>
      <div class="page-head">
        <div>
          <h2>Inbox</h2>
          <p class="sub">
            {results
              ? `${visible.length.toLocaleString()} ${browsing ? 'jobs, all roles' : 'jobs ranked for you'}`
              : error ? '' : 'Loading today’s jobs…'}
            {data && <span class="meta"> · {updatedLabel(data.manifest.generated_at)}</span>}
            {results && <span class="meta"> · scored in {ms} ms</span>}
          </p>
        </div>
        <div class="row">
          <button
            type="button"
            disabled={!!smartHint || !visible.length || smart.s === 'running' || smart.s === 'confirm'}
            title={smartHint || 'AI adds a one-line fit note to your top 50 and lowers clear mismatches'}
            aria-label={smartHint ? `Check my top 50 (${smartHint})` : undefined}
            onClick={askSmart}
          >
            ✦ Check my top 50
          </button>
          <label class="btn" title="Import a roleferret-email-jobs.json file made by RoleFerret Mail">
            ✉ Import email jobs
            <input
              type="file"
              accept="application/json,.json"
              class="sr-only"
              onChange={(e) => {
                const input = e.target as HTMLInputElement;
                importEmail(input.files?.[0]).finally(() => (input.value = ''));
              }}
            />
          </label>
          <a class="btn" href="#/setup">{browsing ? '🎯 Set role preferences' : 'Edit interests'}</a>
        </div>
      </div>
      {browsing && (
        <div class="notice row browse-note" role="status">
          <span>
            <b>You're browsing every role.</b> Set your role preferences and RoleFerret ranks all of these for you. Nothing is
            saved until you do.
          </span>
          <span class="spacer" />
          <a class="btn primary" href="#/setup">🎯 Set role preferences →</a>
        </div>
      )}
      {smartHint && <p class="meta smart-hint">Smart check: {smartHint.toLowerCase()}.</p>}

      <StoreNotice />

      {importNote && (
        <div class={'notice row ' + (importNote.ok ? 'ok' : 'err')} role="status">
          <span>
            {importNote.text}
            {importNote.vocab && <> {VOCAB_NOTE}</>}{' '}
            {!importNote.ok && (
              <a href="#/about">What is RoleFerret Mail?</a>
            )}
          </span>
          <span class="spacer" />
          <button type="button" class="ghost icon" aria-label="Dismiss" onClick={() => setImportNote(null)}>
            ×
          </button>
        </div>
      )}

      {smart.s === 'confirm' && (
        <div class="notice row" role="status">
          <span>
            Send your profile document and the title, company and snippet of your top {smart.n} jobs to {smart.model} in{' '}
            {Math.ceil(smart.n / 10)} calls? Estimated cost {smart.est}.
          </span>
          <span class="spacer" />
          <button type="button" class="primary" onClick={runSmart}>
            Run check
          </button>
          <button type="button" class="ghost" onClick={() => setSmartUi({ s: 'idle' })}>
            Cancel
          </button>
        </div>
      )}
      {smart.s === 'running' && (
        <div class="notice" role="status" aria-live="polite">
          Checking your top jobs… {smart.done} of {smart.n}
        </div>
      )}
      {(smart.s === 'done' || smart.s === 'error') && (
        <div class={'notice row ' + (smart.s === 'done' ? 'ok' : 'err')} role="status">
          <span>{smart.text}</span>
          <span class="spacer" />
          <button type="button" class="ghost icon" aria-label="Dismiss" onClick={() => setSmartUi({ s: 'idle' })}>
            ×
          </button>
        </div>
      )}

      <Filters value={filters} families={profile.families} onChange={changeFilters} defaults={defaults} hasEmail={!!emailPart || filters.source === 'e'} />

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
          {filtersActive(filters, defaults) ? (
            <p>
              Try fewer filters. <button type="button" class="ghost" onClick={() => changeFilters(defaults)}>Clear filters</button>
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
            <JobCard
              key={s.i}
              rec={rec}
              score={s.score}
              familyLabel={familyLabel(s.family)}
              reason={s.reason}
              aiNote={smartById[s.i]?.note}
              isNew={rec.d === data!.today}
            >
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
