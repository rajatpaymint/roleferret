import { useState } from 'preact/hooks';
import { clearDataCache } from '../data/load';
import { familyLabel } from '../profile/library';
import { sanitizeProfile, saveProfile, useProfile } from '../profile/storage';
import { StoreNotice } from '../components/StoreNotice';
import { AiSettings } from '../components/AiSettings';
import { clearAi, getProfileDoc, PROFILE_DOC_MAX, setProfileDoc } from '../ai/config';
import { loadUsage, mergeUsage, USAGE_KEY as AI_USAGE_KEY } from '../ai/usage';
import { MAIL_GUIDE_URL } from '../components/Footer';
import { clearEmailJobs, getEmailJobs, initEmailJobs, replaceEmailJobs, useEmailJobs } from '../state/emailJobs';
import { clearSmart } from '../state/smart';
import { clearJobs, getJobs, initStore, replaceJobs, unhide, useJobs } from '../state/store';

function localDate(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

type Note = { ok: boolean; text: string } | null;

export default function Settings() {
  const profile = useProfile();
  const { jobs, ready } = useJobs();
  const [note, setNote] = useState<Note>(null);
  const { email } = useEmailJobs();
  const emailCount = Object.keys(email).length;
  const hidden = Object.entries(jobs)
    .filter(([, s]) => s.status === 'hidden')
    .sort((a, b) => (b[1].history.at(-1)?.at || '').localeCompare(a[1].history.at(-1)?.at || ''));

  const exportAll = async () => {
    await initStore();
    await initEmailJobs();
    // Never includes an AI key. Smart-check notes are left out (they're redone from the profile document).
    const backup = {
      app: 'roleferret',
      format: 1,
      exportedAt: new Date().toISOString(),
      profile,
      jobState: getJobs(),
      aiUsage: loadUsage(),
      profileDoc: getProfileDoc() || undefined,
      emailJobs: getEmailJobs(),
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
      if (data.format !== 1) throw new Error(`This backup uses format ${JSON.stringify(data.format ?? null)}, which this version can't read (it reads format 1).`);
      // A backup without a (usable) profile keeps the current one.
      const p = sanitizeProfile(data.profile);
      const count = data.jobState && typeof data.jobState === 'object' ? Object.keys(data.jobState).length : 0;
      const what = p ? `your profile and saved jobs` : `your saved jobs (your profile stays as it is)`;
      if (!confirm(`Replace ${what} with this backup (${count} jobs)? This can't be undone.`)) return;
      const kept = await replaceJobs(data.jobState);
      // Older backups have no email jobs; those keep the current ones.
      if (data.emailJobs !== undefined) await replaceEmailJobs(data.emailJobs);
      if (p) saveProfile(p);
      if (typeof data.profileDoc === 'string' && data.profileDoc.trim()) setProfileDoc(data.profileDoc.slice(0, PROFILE_DOC_MAX));
      // Never lowers this month's usage (that would loosen the cap).
      if (data.aiUsage && typeof data.aiUsage === 'object') mergeUsage(data.aiUsage);
      setNote({ ok: true, text: `Imported ${kept} saved ${kept === 1 ? 'job' : 'jobs'}${p ? ' and your profile' : ''}.` });
    } catch (e) {
      setNote({ ok: false, text: `Import failed: ${e instanceof Error ? e.message : String(e)}` });
    }
  };

  const resetAll = async () => {
    if (!confirm('Delete your profile, shortlist, tracker, email jobs, cached jobs and AI key and settings from this browser? Export first if you want a copy.')) return;
    saveProfile(null);
    await clearJobs();
    await clearSmart();
    await clearEmailJobs();
    await clearDataCache();
    try {
      localStorage.removeItem(AI_USAGE_KEY);
    } catch {
      /* storage blocked */
    }
    clearAi();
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
      <StoreNotice />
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
          <h3 class="first">Hidden jobs</h3>
          {!ready ? (
            <p class="sub">Loading…</p>
          ) : !hidden.length ? (
            <p class="sub">Jobs you hide from your inbox or shortlist show up here.</p>
          ) : (
            <ul class="hidden-list">
              {hidden.map(([id, s]) => (
                <li key={id} class="row">
                  <span class="grow">{s.snapshot ? [s.snapshot.t, s.snapshot.c].filter(Boolean).join(' · ') : s.label || `Job ${id}`}</span>
                  <button type="button" class="ghost" onClick={() => unhide(id)}>
                    Unhide
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div class="panel">
          <h3 class="first">Email jobs</h3>
          <p class="sub">
            {emailCount
              ? `${emailCount} ${emailCount === 1 ? 'job' : 'jobs'} imported from your alert emails (kept for 30 days).`
              : 'No email jobs. Import them in the Inbox with a file from RoleFerret Mail.'}{' '}
            <a href={MAIL_GUIDE_URL} target="_blank" rel="noopener noreferrer">How RoleFerret Mail works</a>
          </p>
          {emailCount > 0 && (
            <div class="row gap-top">
              <button
                type="button"
                class="danger"
                onClick={async () => {
                  if (!confirm(`Remove all ${emailCount} email jobs from this browser? Saved or tracked ones stay in your shortlist and tracker.`)) return;
                  await clearEmailJobs();
                  setNote({ ok: true, text: 'Removed all email jobs.' });
                }}
              >
                Remove all email jobs
              </button>
            </div>
          )}
        </div>
      </div>
      <AiSettings />
    </section>
  );
}
