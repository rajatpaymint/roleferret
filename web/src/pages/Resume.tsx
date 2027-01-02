/** Resume match: read a PDF/DOCX in the browser, suggest roles, level, cities, sectors and skills from the
 * keyword rules in resume/analyze.ts, let the visitor fix them, then save a normal profile and open the
 * Inbox. No AI key, no network: the file and its text never leave the page and are not stored. */
import { useState } from 'preact/hooks';
import { CITY_CHIPS, defaultProfile, LEVEL_LABELS, MAX_FAMILIES, SECTOR_LABELS } from '../profile/defaults';
import { FAMILY_INFO } from '../profile/library';
import { loadProfile, saveProfile } from '../profile/storage';
import { LEVELS, type Level } from '../profile/types';
import { navigate } from '../router';
import type { ResumeAnalysis } from '../resume/analyze';

const LABEL = new Map(FAMILY_INFO.map((f) => [f.id, f.label]));
const MAX_SKILLS_SHOWN = 40;

type State =
  | { s: 'idle' }
  | { s: 'reading'; name: string }
  | { s: 'review'; name: string; a: ResumeAnalysis }
  | { s: 'error'; text: string };

function toggle<T>(list: T[], v: T): T[] {
  return list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
}

export default function Resume() {
  const [st, setSt] = useState<State>({ s: 'idle' });
  const [drag, setDrag] = useState(false);

  const pick = async (file: File | undefined) => {
    if (!file) return;
    setSt({ s: 'reading', name: file.name });
    try {
      const [{ extractText }, { analyzeResume }] = await Promise.all([import('../resume/extract'), import('../resume/analyze')]);
      const text = await extractText(file);
      setSt({ s: 'review', name: file.name, a: analyzeResume(text) });
    } catch (e) {
      setSt({ s: 'error', text: e instanceof Error ? e.message : "Couldn't read this file." });
    }
  };

  if (st.s === 'review') return <Review name={st.name} a={st.a} onRestart={() => setSt({ s: 'idle' })} />;

  return (
    <section class="resume-page">
      <h1>Match jobs to your resume</h1>
      <p class="sub lead">
        Upload your resume and we'll suggest the roles, level and cities to search, then rank every job against them.
      </p>
      <label
        class={'drop-zone' + (drag ? ' over' : '')}
        onDragOver={(e) => (e.preventDefault(), setDrag(true))}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          void pick(e.dataTransfer?.files?.[0]);
        }}
      >
        <input
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          class="sr-only"
          disabled={st.s === 'reading'}
          onChange={(e) => {
            const input = e.target as HTMLInputElement;
            void pick(input.files?.[0]);
            input.value = '';
          }}
        />
        <span class="drop-icon" aria-hidden="true">📄</span>
        {st.s === 'reading' ? (
          <b>Reading {st.name}…</b>
        ) : (
          <>
            <b>Choose your resume</b>
            <span class="meta">or drop it here · PDF or Word (.docx)</span>
          </>
        )}
      </label>
      {st.s === 'error' && <div class="notice err" role="alert">{st.text}</div>}
      <p class="meta privacy-line">
        🔒 Your resume is read on this device. It is never uploaded and isn't saved, only the preferences you confirm.
      </p>
    </section>
  );
}

function Review({ name, a, onRestart }: { name: string; a: ResumeAnalysis; onRestart: () => void }) {
  const [families, setFamilies] = useState<string[]>(a.families.map((f) => f.id));
  const [levels, setLevels] = useState<Level[]>(a.levels);
  const [cities, setCities] = useState<string[]>(a.cities.map((c) => c.label));
  const [sectors, setSectors] = useState<string[]>(a.sectors.map((s) => s.id));
  const [skills, setSkills] = useState<string[]>(a.skills);
  const [showAll, setShowAll] = useState(false);

  const hits = new Map(a.allFamilies.map((f) => [f.id, f]));
  const others = FAMILY_INFO.filter((f) => !a.families.some((h) => h.id === f.id));
  const cityOptions = [...new Set([...a.cities.map((c) => c.label), ...CITY_CHIPS])];
  const cityWhy = new Map(a.cities.map((c) => [c.label, c.evidence]));
  const sectorWhy = new Map(a.sectors.map((s) => [s.id, s.evidence]));

  const go = () => {
    const base = loadProfile() ?? defaultProfile();
    saveProfile({
      ...base,
      families,
      titleTermOverrides: {},
      seniority: levels,
      cities,
      sectors,
      skills,
      createdAt: base.createdAt || new Date().toISOString(),
    });
    navigate('/inbox');
  };

  return (
    <section class="resume-page">
      <h1>Here's what we read</h1>
      <p class="sub">
        From <b>{name}</b>
        {a.years > 0 && <> · about {a.years} years of experience</>}
        {a.currentTitle && <> · now “{a.currentTitle}”</>}. Remove anything that's wrong, add what's missing.
      </p>
      {a.chars < 400 && (
        <div class="notice err" role="alert">
          We could read very little text from this file. If it's a scanned PDF, try exporting your resume from Word or Google Docs
          instead.
        </div>
      )}

      <div class="review-card">
        <h3>Roles <span class="meta">up to {MAX_FAMILIES}</span></h3>
        {!a.families.length && <p class="meta">We couldn't tell your role from the resume. Pick one or more below.</p>}
        <div class="review-rows">
          {a.families.map((f) => {
            const on = families.includes(f.id);
            return (
              <div class={'review-row' + (on ? '' : ' off')} key={f.id}>
                <button
                  type="button"
                  class={'chip-link' + (on ? ' on' : '')}
                  aria-pressed={on}
                  disabled={!on && families.length >= MAX_FAMILIES}
                  onClick={() => setFamilies(toggle(families, f.id))}
                >
                  {LABEL.get(f.id) || f.id} {on ? '✕' : '+'}
                </button>
                <span class={'conf ' + f.confidence}>{f.confidence} match</span>
                <span class="meta why">matched {f.evidence.slice(0, 4).map((e) => `“${e.term}”`).join(', ')}</span>
              </div>
            );
          })}
        </div>
        <details class="more-roles">
          <summary>Add another role</summary>
          <div class="choices">
            {others.map((f) => {
              const on = families.includes(f.id);
              const h = hits.get(f.id);
              return (
                <button
                  key={f.id}
                  type="button"
                  class={'chip-link' + (on ? ' on' : '')}
                  aria-pressed={on}
                  disabled={!on && families.length >= MAX_FAMILIES}
                  title={h ? 'A few matches: ' + h.evidence.slice(0, 3).map((e) => e.term).join(', ') : undefined}
                  onClick={() => setFamilies(toggle(families, f.id))}
                >
                  {f.label}
                </button>
              );
            })}
          </div>
        </details>

        <h3>Level</h3>
        {a.levelReason && <p class="meta flush">{a.levelReason}</p>}
        <div class="choices">
          {LEVELS.map((l) => (
            <button key={l} type="button" class={'chip-link' + (levels.includes(l) ? ' on' : '')} aria-pressed={levels.includes(l)} onClick={() => setLevels(toggle(levels, l))}>
              {LEVEL_LABELS[l]}
            </button>
          ))}
        </div>

        <h3>Cities <span class="meta">none = anywhere in India</span></h3>
        <div class="choices">
          {cityOptions.map((c) => (
            <button
              key={c}
              type="button"
              class={'chip-link' + (cities.includes(c) ? ' on' : '')}
              aria-pressed={cities.includes(c)}
              title={cityWhy.get(c) ? 'Found in your ' + cityWhy.get(c) : undefined}
              onClick={() => setCities(toggle(cities, c))}
            >
              {c}
            </button>
          ))}
        </div>

        <h3>Sectors <span class="meta">optional, boosts jobs in these industries</span></h3>
        <div class="choices">
          {Object.entries(SECTOR_LABELS).map(([id, label]) => (
            <button
              key={id}
              type="button"
              class={'chip-link' + (sectors.includes(id) ? ' on' : '')}
              aria-pressed={sectors.includes(id)}
              title={sectorWhy.get(id) ? 'Matched ' + sectorWhy.get(id)!.slice(0, 3).join(', ') : undefined}
              onClick={() => setSectors(toggle(sectors, id))}
            >
              {label}
            </button>
          ))}
        </div>

        <h3>
          Skills <span class="meta">{skills.length} found · jobs asking for these rank higher · click to remove</span>
        </h3>
        <div class="choices skills">
          {(showAll ? a.skills : a.skills.slice(0, MAX_SKILLS_SHOWN)).map((k) => (
            <button key={k} type="button" class={'chip-link small' + (skills.includes(k) ? ' on' : '')} aria-pressed={skills.includes(k)} onClick={() => setSkills(toggle(skills, k))}>
              {k}
            </button>
          ))}
          {!showAll && a.skills.length > MAX_SKILLS_SHOWN && (
            <button type="button" class="chip-link small more" onClick={() => setShowAll(true)}>
              +{a.skills.length - MAX_SKILLS_SHOWN} more
            </button>
          )}
        </div>
      </div>

      <div class="pref-actions">
        <button type="button" class="btn primary xl" disabled={!families.length} onClick={go}>
          See my matches →
        </button>
        <button type="button" class="btn xl ghostish" onClick={onRestart}>Use a different file</button>
      </div>
      <p class="meta privacy-line">🔒 Only these choices are saved, in this browser. Your resume text isn't kept.</p>
    </section>
  );
}
