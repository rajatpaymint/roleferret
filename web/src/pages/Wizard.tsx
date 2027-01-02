import { useEffect, useMemo, useState } from 'preact/hooks';
import { loadRecords, shardsFor } from '../data/load';
import { CITY_CHIPS, defaultProfile, LEVEL_LABELS, MAX_FAMILIES, SECTOR_LABELS } from '../profile/defaults';
import { FAMILY_INFO, SECTOR_IDS } from '../profile/library';
import { loadProfile, saveProfile } from '../profile/storage';
import { LEVELS, type Level, type Profile } from '../profile/types';
import { navigate } from '../router';
import { scoreInWorker, warmScorer } from '../score/client';
import { ResumeStart } from '../components/ResumeStart';
import type { ResumeProfile } from '../ai/resume';

const STEPS = ['Roles', 'Seniority', 'Location', 'Sectors', 'Never show'];
const DEFAULT_TERMS = new Map(FAMILY_INFO.map((f) => [f.id, f.title_terms]));

function splitList(text: string): string[] {
  return text.split(/[,\n]/).map((s) => s.trim()).filter(Boolean);
}

function toggle<T>(list: T[], v: T): T[] {
  return list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
}

function Chip({ on, onClick, children, disabled }: { on: boolean; onClick: () => void; children: preact.ComponentChildren; disabled?: boolean }) {
  return (
    <button type="button" class={'chip-link' + (on ? ' on' : '')} aria-pressed={on} onClick={onClick} disabled={disabled}>
      {children}
    </button>
  );
}

type Preview = { state: 'idle' } | { state: 'loading' } | { state: 'error'; scoring: boolean } | { state: 'ok'; n: number; strong: number };

export default function Wizard() {
  const existing = loadProfile();
  const [p, setP] = useState<Profile>(() => existing ?? defaultProfile());
  const [step, setStep] = useState(0);
  const [advanced, setAdvanced] = useState(() => Object.keys(p.titleTermOverrides).length > 0);
  const [termText, setTermText] = useState<Record<string, string>>(() =>
    Object.fromEntries(FAMILY_INFO.map((f) => [f.id, (p.titleTermOverrides[f.id] || f.title_terms).join(', ')])),
  );
  const [cityInput, setCityInput] = useState('');
  const [neverTitles, setNeverTitles] = useState(p.neverTitles.join(', '));
  const [neverCompanies, setNeverCompanies] = useState(p.neverCompanies.join('\n'));
  const [preview, setPreview] = useState<Preview>({ state: 'idle' });

  const update = (patch: Partial<Profile>) => setP((cur) => ({ ...cur, ...patch }));

  // The profile as it would be saved now (free-text fields parsed).
  const draft: Profile = useMemo(
    () => ({ ...p, neverTitles: splitList(neverTitles), neverCompanies: splitList(neverCompanies) }),
    [p, neverTitles, neverCompanies],
  );

  // Live preview, debounced; the worker keeps the records between calls.
  useEffect(() => {
    if (!draft.families.length) {
      setPreview({ state: 'idle' });
      return;
    }
    let live = true;
    const t = setTimeout(() => {
      setPreview((cur) => (cur.state === 'ok' ? cur : { state: 'loading' }));
      warmScorer();
      loadRecords(shardsFor(draft))
        .then(
          ({ parts }) =>
            scoreInWorker(draft, parts).then(
              (res) => live && setPreview({ state: 'ok', n: res.results.length, strong: res.results.filter((r) => r.score >= 70).length }),
              () => live && setPreview({ state: 'error', scoring: true }),
            ),
          () => live && setPreview({ state: 'error', scoring: false }),
        );
    }, 250);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [draft]);

  const setTerms = (id: string, text: string) => {
    setTermText((cur) => ({ ...cur, [id]: text }));
    const terms = splitList(text);
    const def = DEFAULT_TERMS.get(id) || [];
    const overrides = { ...p.titleTermOverrides };
    if (!terms.length || terms.join(',') === def.join(',')) delete overrides[id];
    else overrides[id] = terms;
    update({ titleTermOverrides: overrides });
  };

  const addCity = () => {
    const c = cityInput.trim();
    if (c && !p.cities.some((x) => x.toLowerCase() === c.toLowerCase())) update({ cities: [...p.cities, c] });
    setCityInput('');
  };

  /** Start over from a clean profile (when the current one breaks scoring). */
  /** Pre-fill from a resume: only fields the AI found are replaced. */
  const fromResume = (r: ResumeProfile) =>
    setP((cur) => ({
      ...cur,
      families: r.families.length ? r.families : cur.families,
      seniority: r.seniority.length ? r.seniority : cur.seniority,
      cities: r.cities.length ? r.cities : cur.cities,
      sectors: r.sectors.length ? r.sectors : cur.sectors,
    }));

  const resetProfile = () => {
    saveProfile(null);
    const fresh = defaultProfile();
    setP(fresh);
    setTermText(Object.fromEntries(FAMILY_INFO.map((f) => [f.id, f.title_terms.join(', ')])));
    setNeverTitles('');
    setNeverCompanies('');
    setStep(0);
  };

  const finish = () => {
    saveProfile({ ...draft, createdAt: existing?.createdAt || new Date().toISOString() });
    navigate('/inbox');
  };

  const canNext = step !== 0 || p.families.length > 0;
  const last = step === STEPS.length - 1;
  const customCities = p.cities.filter((c) => !CITY_CHIPS.includes(c));

  return (
    <section class="wizard">
      <div class="wiz-head">
        <div>
          <h2>{existing ? 'Edit your interests' : 'Set up your interests'}</h2>
          <p class="sub">Five quick steps. Everything stays in this browser.</p>
        </div>
        <div class="pill preview" aria-live="polite">
          {preview.state === 'idle' && <span>Pick a role to see matches</span>}
          {preview.state === 'loading' && <span>Loading jobs…</span>}
          {preview.state === 'error' && !preview.scoring && <span>Couldn't load jobs</span>}
          {preview.state === 'error' && preview.scoring && (
            <span>
              Couldn't rank jobs ·{' '}
              <button type="button" class="ghost link" onClick={resetProfile}>
                Reset profile
              </button>
            </span>
          )}
          {preview.state === 'ok' && (
            <span>
              ≈ <b>{preview.n.toLocaleString()}</b> match · <b>{preview.strong.toLocaleString()}</b> strong
            </span>
          )}
        </div>
      </div>

      <ol class="steps" aria-label="Steps">
        {STEPS.map((s, i) => (
          <li key={s}>
            <button
              type="button"
              class={'step' + (i === step ? ' on' : i < step ? ' done' : '')}
              aria-current={i === step ? 'step' : undefined}
              disabled={i > step && !p.families.length}
              onClick={() => setStep(i)}
            >
              <span class="dot">{i + 1}</span>
              <span class="lbl">{s}</span>
            </button>
          </li>
        ))}
      </ol>

      <div class="panel wiz-body">
        {step === 0 && (
          <>
            <a class="resume-cta" href="#/resume">
              <span aria-hidden="true">📄</span>
              <span><b>Start from your resume</b> — we read it on this device and suggest roles, level and cities. No AI key needed.</span>
              <span aria-hidden="true">→</span>
            </a>
            <ResumeStart onProfile={fromResume} />
            <h3>Which roles? <span class="meta">Pick 1 to {MAX_FAMILIES}.</span></h3>
            <div class="choices">
              {FAMILY_INFO.map((f) => {
                const on = p.families.includes(f.id);
                return (
                  <Chip
                    key={f.id}
                    on={on}
                    disabled={!on && p.families.length >= MAX_FAMILIES}
                    onClick={() => update({ families: toggle(p.families, f.id) })}
                  >
                    {f.label}
                  </Chip>
                );
              })}
            </div>
            <label class="check adv">
              <input type="checkbox" checked={advanced} onChange={(e) => setAdvanced((e.target as HTMLInputElement).checked)} />
              Advanced: edit the title terms for each role
            </label>
            {advanced &&
              p.families.map((id) => (
                <div key={id} class="terms">
                  <label for={'terms-' + id}>{FAMILY_INFO.find((f) => f.id === id)?.label}</label>
                  <textarea
                    id={'terms-' + id}
                    rows={3}
                    value={termText[id]}
                    placeholder={(DEFAULT_TERMS.get(id) || []).join(', ')}
                    onInput={(e) => setTerms(id, (e.target as HTMLTextAreaElement).value)}
                    onBlur={() => !splitList(termText[id] || '').length && setTerms(id, (DEFAULT_TERMS.get(id) || []).join(', '))}
                  />
                  <span class="meta">Comma separated. A job matches this role when its title contains one of these. Leave it empty for the defaults.</span>
                </div>
              ))}
          </>
        )}

        {step === 1 && (
          <>
            <h3>Which levels? <span class="meta">Other levels rank lower; they aren't hidden. Pick none for any level.</span></h3>
            <div class="choices">
              {LEVELS.map((l: Level) => (
                <Chip key={l} on={p.seniority.includes(l)} onClick={() => update({ seniority: toggle(p.seniority, l) })}>
                  {LEVEL_LABELS[l]}
                </Chip>
              ))}
            </div>
            <label class="check adv">
              <input
                type="checkbox"
                checked={!!p.leadershipOnly}
                onChange={(e) => update({ leadershipOnly: (e.target as HTMLInputElement).checked })}
              />
              Leadership roles only: hide individual engineer and developer titles (founding roles still show)
            </label>
          </>
        )}

        {step === 2 && (
          <>
            <h3>Where?</h3>
            <label class="check anywhere">
              <input type="checkbox" checked={!!p.anywhere} onChange={(e) => update({ anywhere: (e.target as HTMLInputElement).checked })} />
              Anywhere / no location preference
            </label>
            {p.anywhere && <p class="meta flush">Every location ranks the same. The choices below are kept for when you turn this off.</p>}
            <div class={p.anywhere ? 'loc-prefs muted' : 'loc-prefs'}>
              <div class="choices">
                {CITY_CHIPS.map((c) => (
                  <Chip key={c} on={p.cities.includes(c)} onClick={() => update({ cities: toggle(p.cities, c) })}>
                    {c}
                  </Chip>
                ))}
                {customCities.map((c) => (
                  <Chip key={c} on onClick={() => update({ cities: p.cities.filter((x) => x !== c) })}>
                    {c} ×
                  </Chip>
                ))}
              </div>
              <form
                class="row city-add"
                onSubmit={(e) => {
                  e.preventDefault();
                  addCity();
                }}
              >
                <input
                  placeholder="Another city"
                  aria-label="Another city"
                  value={cityInput}
                  onInput={(e) => setCityInput((e.target as HTMLInputElement).value)}
                />
                <button type="submit" disabled={!cityInput.trim()}>Add</button>
              </form>
              <div class="toggles">
                <label class="check">
                  <input type="checkbox" checked={p.remoteIndia} onChange={(e) => update({ remoteIndia: (e.target as HTMLInputElement).checked })} />
                  Remote (India)
                </label>
                <label class="check">
                  <input type="checkbox" checked={!!p.remoteOnly} onChange={(e) => update({ remoteOnly: (e.target as HTMLInputElement).checked })} />
                  Remote only
                </label>
                <label class="check">
                  <input type="checkbox" checked={p.globalRemote} onChange={(e) => update({ globalRemote: (e.target as HTMLInputElement).checked })} />
                  Global remote
                </label>
                <label class="check">
                  <input type="checkbox" checked={p.relocate} onChange={(e) => update({ relocate: (e.target as HTMLInputElement).checked })} />
                  Open to relocating abroad
                </label>
              </div>
              <div class="slider">
                <span class="meta">India first</span>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  aria-label="India first to no preference"
                  value={Math.round((1 - p.indiaFirst) * 100)}
                  onInput={(e) => update({ indiaFirst: 1 - Number((e.target as HTMLInputElement).value) / 100 })}
                />
                <span class="meta">No preference</span>
              </div>
            </div>
          </>
        )}

        {step === 3 && (
          <>
            <h3>Any sectors you'd like boosted? <span class="meta">Optional.</span></h3>
            <div class="choices">
              {SECTOR_IDS.map((s) => (
                <Chip key={s} on={p.sectors.includes(s)} onClick={() => update({ sectors: toggle(p.sectors, s) })}>
                  {SECTOR_LABELS[s] || s}
                </Chip>
              ))}
            </div>
          </>
        )}

        {step === 4 && (
          <>
            <h3>Never show me… <span class="meta">Optional.</span></h3>
            <div class="grid2">
              <div class="terms">
                <label for="never-titles">Title words</label>
                <textarea
                  id="never-titles"
                  rows={4}
                  placeholder="e.g. intern, recruiter"
                  value={neverTitles}
                  onInput={(e) => setNeverTitles((e.target as HTMLTextAreaElement).value)}
                />
                <span class="meta">Comma or one per line.</span>
              </div>
              <div class="terms">
                <label for="never-companies">Companies</label>
                <textarea
                  id="never-companies"
                  rows={4}
                  placeholder="One per line"
                  value={neverCompanies}
                  onInput={(e) => setNeverCompanies((e.target as HTMLTextAreaElement).value)}
                />
                <span class="meta">"Acme Pvt Ltd" also hides "Acme Technologies".</span>
              </div>
            </div>
          </>
        )}

        <div class="row wiz-nav">
          <button type="button" class="ghost" disabled={step === 0} onClick={() => setStep(step - 1)}>
            ← Back
          </button>
          <span class="spacer" />
          {last ? (
            <button type="button" class="primary" disabled={!p.families.length} onClick={finish}>
              See my jobs →
            </button>
          ) : (
            <button type="button" class="primary" disabled={!canNext} onClick={() => setStep(step + 1)}>
              Next →
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
