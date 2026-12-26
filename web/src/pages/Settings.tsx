import { useState } from 'preact/hooks';
import { clearDataCache } from '../data/load';
import { familyLabel } from '../profile/library';
import { sanitizeProfile, saveProfile, useProfile } from '../profile/storage';
import { clearJobs, getJobs, initStore, replaceJobs } from '../state/store';

const AI_USAGE_KEY = 'rf.aiUsage';

function readAiUsage(): unknown {
  try {
    const raw = localStorage.getItem(AI_USAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function localDate(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

type Note = { ok: boolean; text: string } | null;

export default function Settings() {
  const profile = useProfile();
  const [note, setNote] = useState<Note>(null);

  const exportAll = async () => {
    await initStore();
    // Never includes an AI key.
    const backup = {
      app: 'roleferret',
      format: 1,
      exportedAt: new Date().toISOString(),
      profile,
      jobState: getJobs(),
      aiUsage: readAiUsage(),
    };
    const blob = new Blob([JSON.stringify(backup, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `roleferret-backup-${localDate()}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    const n = Object.keys(backup.jobState).length;
    setNote({ ok: true, text: `Exported ${n} saved ${n === 1 ? 'job' : 'jobs'} and your profile.` });
  };

  const importFile = async (file: File | undefined) => {
    if (!file) return;
    try {
      const data = JSON.parse(await file.text());
      if (!data || data.app !== 'roleferret') throw new Error('This is not a RoleFerret backup file.');
      const p = sanitizeProfile(data.profile);
      const count = data.jobState && typeof data.jobState === 'object' ? Object.keys(data.jobState).length : 0;
      if (!confirm(`Replace your profile and saved jobs with this backup (${count} jobs)? This can't be undone.`)) return;
      saveProfile(p);
      const kept = await replaceJobs(data.jobState);
      if (data.aiUsage && typeof data.aiUsage === 'object') {
        try {
          localStorage.setItem(AI_USAGE_KEY, JSON.stringify(data.aiUsage));
        } catch {
          /* storage blocked */
        }
      }
      setNote({ ok: true, text: `Imported ${kept} saved ${kept === 1 ? 'job' : 'jobs'}${p ? ' and your profile' : ''}.` });
    } catch (e) {
      setNote({ ok: false, text: `Import failed: ${e instanceof Error ? e.message : String(e)}` });
    }
  };

  const resetAll = async () => {
    if (!confirm('Delete your profile, shortlist, tracker and cached jobs from this browser? Export first if you want a copy.')) return;
    saveProfile(null);
    await clearJobs();
    await clearDataCache();
    try {
      localStorage.removeItem(AI_USAGE_KEY);
    } catch {
      /* storage blocked */
    }
    setNote({ ok: true, text: 'Everything is cleared from this browser.' });
  };

  return (
    <section>
      <div class="page-head">
        <div>
          <h2>Settings</h2>
          <p class="sub">Everything here lives only in this browser.</p>
        </div>
      </div>
      {note && (
        <div class={'notice ' + (note.ok ? 'ok' : 'err')} role="status">
          {note.text}
        </div>
      )}
      <div class="grid2">
        <div class="panel">
          <h3 class="first">Your interests</h3>
          {profile ? (
            <p class="sub">{profile.families.map(familyLabel).join(' · ')}</p>
          ) : (
            <p class="sub">Not set up yet.</p>
          )}
          <div class="row gap-top">
            <a class="btn primary" href="#/setup">{profile ? 'Edit interests' : 'Set up'}</a>
          </div>
        </div>

        <div class="panel">
          <h3 class="first">Your data</h3>
          <p class="sub">Move your profile, shortlist and tracker to another device with a backup file. AI keys are never exported.</p>
          <div class="row gap-top">
            <button type="button" onClick={exportAll}>Export backup</button>
            <label class="btn">
              Import backup
              <input
                type="file"
                accept="application/json,.json"
                class="sr-only"
                onChange={(e) => {
                  const input = e.target as HTMLInputElement;
                  importFile(input.files?.[0]).finally(() => (input.value = ''));
                }}
              />
            </label>
            <button type="button" class="danger" onClick={resetAll}>Reset everything</button>
          </div>
        </div>

        <div class="panel">
          <h3 class="first">AI (bring your own key)</h3>
          <p class="sub">Coming soon: use your own Anthropic or OpenAI key to set up from a resume and draft tailored applications. Calls go straight from your browser to the provider.</p>
        </div>
      </div>
    </section>
  );
}
