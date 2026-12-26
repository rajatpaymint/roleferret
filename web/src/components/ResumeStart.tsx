/** Wizard step 1: "Start from my resume". Reads the file locally, shows what will be sent and the cost
 * estimate, then asks the AI for a profile that pre-fills the wizard. */
import { useState } from 'preact/hooks';
import { getProfileDoc, modelsFor, NO_KEY_HINT, setProfileDoc, useAi } from '../ai/config';
import { costOf, formatCost } from '../ai/usage';
import type { ResumeProfile } from '../ai/resume';

type State =
  | { s: 'idle' }
  | { s: 'reading' }
  | { s: 'ready'; text: string; name: string; est: number }
  | { s: 'sending' }
  | { s: 'done'; text: string }
  | { s: 'error'; text: string };

export function ResumeStart({ onProfile }: { onProfile: (p: ResumeProfile) => void }) {
  const { hasKey, settings } = useAi();
  const [st, setSt] = useState<State>({ s: 'idle' });

  const pick = async (file: File | undefined) => {
    if (!file) return;
    setSt({ s: 'reading' });
    try {
      const { extractText, resumeTokenEstimate } = await import('../ai/resume');
      const text = await extractText(file);
      const t = resumeTokenEstimate(text);
      setSt({ s: 'ready', text, name: file.name, est: costOf(modelsFor(settings).check, t.inTokens, t.outTokens) });
    } catch (e) {
      setSt({ s: 'error', text: e instanceof Error ? e.message : "Couldn't read this file." });
    }
  };

  const send = async (text: string) => {
    setSt({ s: 'sending' });
    try {
      const { profileFromResume } = await import('../ai/resume');
      const p = await profileFromResume(text);
      // Don't silently replace a profile document the visitor already has (and may have edited).
      const existing = getProfileDoc().trim();
      const keepDoc =
        !!p.profileDoc &&
        !!existing &&
        existing !== p.profileDoc.trim() &&
        !confirm('Replace your saved profile document with the one read from this resume? Your current one will be lost.');
      const savedDoc = !!p.profileDoc && !keepDoc;
      if (savedDoc) setProfileDoc(p.profileDoc);
      onProfile(p);
      const bits = [
        p.families.length && `${p.families.length} role${p.families.length === 1 ? '' : 's'}`,
        p.seniority.length && 'levels',
        p.cities.length && 'cities',
        p.sectors.length && 'sectors',
      ].filter(Boolean);
      setSt({
        s: 'done',
        text: `Pre-filled ${bits.join(', ') || 'nothing from the steps'}${savedDoc ? ' and saved your profile document (edit it in Settings)' : keepDoc ? ' (your profile document was kept as it was)' : ''}. Check each step before you finish.`,
      });
    } catch (e) {
      const { errorText } = await import('../ai/providers');
      setSt({ s: 'error', text: errorText(e) });
    }
  };

  return (
    <div class="resume-start">
      <div class="row">
        <label class={'btn' + (hasKey ? '' : ' is-disabled')} aria-disabled={!hasKey} title={hasKey ? undefined : NO_KEY_HINT}>
          📄 Start from my resume
          <input
            type="file"
            accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            class="sr-only"
            disabled={!hasKey || st.s === 'reading' || st.s === 'sending'}
            onChange={(e) => {
              const input = e.target as HTMLInputElement;
              pick(input.files?.[0]).finally(() => (input.value = ''));
            }}
          />
        </label>
        <span class="meta">
          {hasKey ? 'PDF or DOCX. Read in your browser; only the text goes to your AI provider.' : NO_KEY_HINT + '.'}
        </span>
      </div>
      {st.s === 'reading' && <p class="meta" aria-live="polite">Reading the file in your browser…</p>}
      {st.s === 'sending' && <p class="meta" aria-live="polite">Asking the AI to read your resume…</p>}
      {st.s === 'error' && (
        <div class="notice err" role="alert">
          {st.text}
        </div>
      )}
      {st.s === 'done' && (
        <div class="notice ok" role="status">
          {st.text}
        </div>
      )}
      {st.s === 'ready' && (
        <div class="notice row" role="status">
          <span>
            Read {st.text.split(/\s+/).length.toLocaleString()} words from {st.name}. Send the text to your AI provider? Estimated
            cost {formatCost(st.est)}.
          </span>
          <span class="spacer" />
          <button type="button" class="primary" onClick={() => send(st.text)}>
            Send
          </button>
          <button type="button" class="ghost" onClick={() => setSt({ s: 'idle' })}>
            Cancel
          </button>
          <details class="extracted">
            <summary>See the text that will be sent</summary>
            <pre>{st.text}</pre>
          </details>
        </div>
      )}
    </div>
  );
}
