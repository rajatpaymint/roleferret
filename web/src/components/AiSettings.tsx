/** Settings → AI: provider, key, models, monthly cap and usage. */
import { useState } from 'preact/hooks';
import {
  DEFAULT_MODELS,
  forgetKey,
  getKey,
  getProfileDoc,
  PROFILE_DOC_MAX,
  setProfileDoc,
  isRemembered,
  keyHint,
  PROVIDERS,
  saveSettings,
  setKey,
  useAi,
  type Provider,
} from '../ai/config';
import { formatCost, loadUsage, resetUsage } from '../ai/usage';

type Note = { ok: boolean; text: string } | null;

function ProfileDoc() {
  const { hasProfileDoc } = useAi();
  const [text, setText] = useState(getProfileDoc);
  const [saved, setSaved] = useState(false);
  const dirty = text !== getProfileDoc();
  return (
    <div class="panel ai-panel">
      <h3 class="first">Your profile document</h3>
      <p class="sub">
        The facts AI drafting and checks may use: roles, employers, dates, achievements with numbers, skills and education, in
        markdown. Drafts use only what's here. "Start from my resume" in setup fills it for you. Stored only in this browser.
      </p>
      <textarea
        class="profile-doc"
        rows={14}
        maxLength={PROFILE_DOC_MAX}
        aria-label="Profile document"
        placeholder={'# Your name\n\n## Roles\n- Title, Employer (2021–2025): achievement with a number\n\n## Skills\n...\n\n## Education\n...'}
        value={text}
        onInput={(e) => {
          setText((e.target as HTMLTextAreaElement).value);
          setSaved(false);
        }}
      />
      <div class="row gap-top">
        <button
          type="button"
          class="primary"
          disabled={!dirty}
          onClick={() => {
            setProfileDoc(text);
            setSaved(true);
          }}
        >
          Save profile document
        </button>
        {hasProfileDoc && (
          <button
            type="button"
            class="ghost"
            onClick={() => {
              if (!confirm('Delete your profile document from this browser?')) return;
              setProfileDoc('');
              setText('');
            }}
          >
            Delete
          </button>
        )}
        {saved && !dirty && <span class="meta ok">Saved.</span>}
      </div>
    </div>
  );
}

export function AiSettings() {
  return (
    <>
      <AiKeyPanel />
      <ProfileDoc />
    </>
  );
}

function AiKeyPanel() {
  const { settings, hasKey, mock } = useAi();
  const [keyInput, setKeyInput] = useState('');
  const [remember, setRemember] = useState(isRemembered);
  const [note, setNote] = useState<Note>(null);
  const [testing, setTesting] = useState(false);
  const usage = loadUsage();
  const defaults = DEFAULT_MODELS[settings.provider];

  const saveKey = () => {
    if (!keyInput.trim()) return;
    setKey(keyInput, remember);
    setKeyInput('');
    setNote({ ok: true, text: remember ? 'Key saved on this device.' : 'Key saved for this browser session.' });
  };

  const toggleRemember = (on: boolean) => {
    setRemember(on);
    // Move an already saved key to the chosen storage.
    if (hasKey && !mock) setKey(getKey(), on);
  };

  const test = async () => {
    setTesting(true);
    setNote(null);
    try {
      const { testKey } = await import('../ai/providers');
      const model = await testKey();
      setNote({ ok: true, text: `The key works (${model}).` });
    } catch (e) {
      const { errorText } = await import('../ai/providers');
      setNote({ ok: false, text: errorText(e) });
    } finally {
      setTesting(false);
    }
  };

  const num = (e: Event) => Number((e.target as HTMLInputElement).value);
  const str = (e: Event) => (e.target as HTMLInputElement).value;

  return (
    <div class="panel ai-panel">
      <h3 class="first">AI (bring your own key)</h3>
      <p class="sub">
        Optional. Use your own Anthropic or OpenAI key to set up from a resume, draft tailored applications and check your top
        jobs. Calls go straight from your browser to the provider; RoleFerret has no server and never sees your key.
      </p>
      {mock && <div class="notice ok">Dev mock provider is on (?mockai). No real calls are made.</div>}
      {note && (
        <div class={'notice ' + (note.ok ? 'ok' : 'err')} role="status">
          {note.text}
        </div>
      )}

      <div class="ai-grid">
        <label class="field">
          <span>Provider</span>
          <select
            value={settings.provider}
            onChange={(e) => saveSettings({ ...settings, provider: str(e) as Provider, draftModel: '', checkModel: '' })}
          >
            {PROVIDERS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>

        {/* Not a <form>: a submitted form with a password field makes password managers offer to save the key. */}
        <div class="field">
          <span>API key {hasKey && !mock && <span class="meta">· saved ({keyHint()})</span>}</span>
          <div class="row">
            <input
              type="password"
              autocomplete="new-password"
              spellcheck={false}
              data-1p-ignore
              data-lpignore="true"
              onKeyDown={(e) => {
                if (e.key !== 'Enter') return;
                e.preventDefault();
                if (keyInput.trim()) saveKey();
              }}
              placeholder={hasKey && !mock ? 'Replace the saved key' : settings.provider === 'anthropic' ? 'sk-ant-…' : 'sk-…'}
              aria-label="API key"
              value={keyInput}
              onInput={(e) => setKeyInput(str(e))}
            />
            <button type="button" disabled={!keyInput.trim()} onClick={saveKey}>
              Save key
            </button>
          </div>
        </div>
      </div>

      <label class="check gap-top">
        <input type="checkbox" checked={remember} onChange={(e) => toggleRemember((e.target as HTMLInputElement).checked)} />
        Remember on this device
      </label>
      <p class="meta risk">
        {remember
          ? 'Your key is stored in this browser until you forget it. Anyone who can use this browser profile, or a malicious extension, could read it. Use a key with a spending limit, and don’t tick this on a shared computer.'
          : 'Your key is kept only until you close this tab or browser. Tick the box to keep it on this device (less safe on shared computers).'}
      </p>
      <div class="row">
        <button type="button" onClick={test} disabled={!hasKey || testing}>
          {testing ? 'Testing…' : 'Test key'}
        </button>
        <button
          type="button"
          class="ghost"
          disabled={!hasKey || mock}
          onClick={() => {
            forgetKey();
            setNote({ ok: true, text: 'Key removed from this browser.' });
          }}
        >
          Forget key
        </button>
      </div>

      <h3>Models</h3>
      <div class="ai-grid">
        <label class="field">
          <span>Drafting</span>
          <input
            placeholder={defaults.draft}
            value={settings.draftModel}
            onChange={(e) => saveSettings({ ...settings, draftModel: str(e) })}
          />
        </label>
        <label class="field">
          <span>Checks (resume reading, truth check, smart check)</span>
          <input
            placeholder={defaults.check}
            value={settings.checkModel}
            onChange={(e) => saveSettings({ ...settings, checkModel: str(e) })}
          />
        </label>
      </div>
      <p class="meta">Leave empty for the defaults shown.</p>

      <h3>Usage this month</h3>
      <div class="row">
        <span class="pill">
          <b>{(usage.inTokens + usage.outTokens).toLocaleString()}</b> tokens
        </span>
        <span class="pill">
          <b>{formatCost(usage.cost)}</b> estimated
        </span>
        <span class="pill">
          <b>{usage.calls}</b> calls
        </span>
        <button type="button" class="ghost" onClick={resetUsage}>
          Reset tally
        </button>
      </div>
      <label class="field gap-top cap">
        <span>Monthly cap (US$)</span>
        <input
          type="number"
          min={0}
          step={0.5}
          placeholder="No cap"
          value={settings.cap || ''}
          onChange={(e) => saveSettings({ ...settings, cap: num(e) })}
        />
      </label>
      <p class="meta">
        AI calls stop when this month's estimated spend reaches the cap. Costs are estimates from a built-in price table; your
        provider's bill is the real figure.
      </p>
    </div>
  );
}
