/** Draft dialog for a shortlisted job: paste the job description, draft with the truth check, review, then
 * save as PDF or DOCX. Loaded only when a Draft button is clicked. */
import { useEffect, useRef, useState } from 'preact/hooks';
import { getProfileDoc, NO_KEY_HINT, NO_PROFILE_HINT, useAi } from '../ai/config';
import { draftCostEstimate, makeDraft, type Phase } from '../ai/draft';
import { errorText } from '../ai/providers';
import { CoverPage, printPage, ResumePage, type PageKind } from '../ai/templates/pages';
import type { Draft } from '../ai/types';
import { formatCost } from '../ai/usage';
import type { JobRecord } from '../data/types';
import { setDraft } from '../state/store';
import { safeUrl } from '../util';
import './DraftModal.css';

const MIN_JD = 150;

export interface DraftModalProps {
  id: string;
  rec: JobRecord;
  draft?: Draft;
  onClose: () => void;
}

export default function DraftModal({ id, rec, draft, onClose }: DraftModalProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const { hasKey, hasProfileDoc } = useAi();
  const [jd, setJd] = useState('');
  const [phase, setPhase] = useState<Phase | null>(null);
  const [error, setError] = useState('');
  const [tab, setTab] = useState<PageKind>('resume');
  const [busyDocx, setBusyDocx] = useState(false);
  const [redo, setRedo] = useState(!draft);
  /** which page last printed past one A4 sheet */
  const [tooLong, setTooLong] = useState<PageKind | null>(null);
  const url = safeUrl(rec.u);
  const profileDoc = getProfileDoc();
  const canDraft = hasKey && hasProfileDoc && jd.trim().length >= MIN_JD && !phase;

  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
  }, []);

  const run = async () => {
    setError('');
    try {
      const out = await makeDraft(rec, jd.trim(), profileDoc, setPhase);
      setDraft(id, out);
      setRedo(false);
      setTab('resume');
      setTooLong(null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setPhase(null);
    }
  };

  const docx = async (kind: PageKind) => {
    if (!draft) return;
    setBusyDocx(true);
    try {
      const { downloadDocx } = await import('../ai/docx');
      await downloadDocx(kind, draft, rec.c);
    } catch {
      setError("Couldn't build the DOCX file. Try again, or use Save as PDF.");
    } finally {
      setBusyDocx(false);
    }
  };

  const hint = !hasKey ? NO_KEY_HINT : !hasProfileDoc ? NO_PROFILE_HINT : '';

  return (
    <dialog
      ref={ref}
      class="modal"
      aria-labelledby="draft-title"
      onClose={onClose}
      onClick={(e) => e.target === ref.current && ref.current?.close()}
    >
      <div class="modal-in">
        <div class="modal-head">
          <div>
            <div class="meta">Draft for</div>
            <h3 id="draft-title" class="first">
              {rec.t}
              {rec.c && <span class="meta"> · {rec.c}</span>}
            </h3>
          </div>
          <button type="button" class="ghost icon" aria-label="Close" onClick={() => ref.current?.close()}>
            ×
          </button>
        </div>

        <div class="notice safety">Review before you use it. RoleFerret never submits applications.</div>

        {error && (
          <div class="notice err" role="alert">
            {error}
          </div>
        )}

        {redo || !draft ? (
          <>
            <div class="row">
              <label for="jd" class="grow-label">
                Paste the job description
              </label>
              {url && (
                <a class="btn" href={url} target="_blank" rel="noopener noreferrer nofollow">
                  Open posting ↗
                </a>
              )}
            </div>
            <textarea
              id="jd"
              rows={10}
              placeholder="Open the posting, copy the full description, and paste it here."
              value={jd}
              disabled={!!phase}
              onInput={(e) => setJd((e.target as HTMLTextAreaElement).value)}
            />
            <p class="meta">
              The draft uses only facts from your profile document; a second check removes anything it can't trace back to it.
              {jd.trim().length > 0 && jd.trim().length < MIN_JD && ' Paste the full description (a few paragraphs).'}
            </p>
            <div class="row">
              <button type="button" class="primary" disabled={!canDraft} title={hint || undefined} onClick={run}>
                {phase === 'drafting' ? 'Drafting…' : phase === 'checking' ? 'Checking facts…' : '✎ Draft resume and cover letter'}
              </button>
              {draft && !phase && (
                <button type="button" class="ghost" onClick={() => setRedo(false)}>
                  Back to the current draft
                </button>
              )}
              <span class="meta">
                {hint
                  ? hint + '.'
                  : jd.trim().length >= MIN_JD
                    ? `Estimated cost ${formatCost(draftCostEstimate(rec, jd, profileDoc))} (two calls).`
                    : ''}
              </span>
            </div>
          </>
        ) : (
          <>
            <div class="row">
              <div class="tabs" role="tablist">
                <button type="button" role="tab" aria-selected={tab === 'resume'} class={tab === 'resume' ? 'on' : ''} onClick={() => setTab('resume')}>
                  Resume
                </button>
                <button type="button" role="tab" aria-selected={tab === 'cover'} class={tab === 'cover' ? 'on' : ''} onClick={() => setTab('cover')}>
                  Cover letter
                </button>
              </div>
              <span class="spacer" />
              <button type="button" class="primary" onClick={() => setTooLong(printPage(tab, draft) ? tab : null)}>
                Save as PDF
              </button>
              <button type="button" disabled={busyDocx} onClick={() => docx(tab)}>
                {busyDocx ? 'Building…' : 'Download DOCX'}
              </button>
              <button type="button" class="ghost" onClick={() => setRedo(true)}>
                Redraft
              </button>
            </div>
            {tooLong === tab && (
              <div class="notice warn" role="status">
                Too long for one page: trim it, or use the DOCX download.
              </div>
            )}
            {draft.unmatched?.length ? (
              <div class="notice warn unmatched" role="alert">
                <b>Flagged but couldn't be located automatically: review these before using the draft.</b>
                <ul>
                  {draft.unmatched.map((u, i) => (
                    <li key={i}>{u}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {draft.removed?.length ? (
              <details class="removed">
                <summary>
                  The truth check removed {draft.removed.length} unsupported {draft.removed.length === 1 ? 'item' : 'items'}
                </summary>
                <ul>
                  {draft.removed.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </details>
            ) : draft.unmatched?.length ? null : (
              <p class="meta">The truth check found nothing unsupported.</p>
            )}
            <div class="draft-preview">{tab === 'resume' ? <ResumePage draft={draft} /> : <CoverPage draft={draft} />}</div>
          </>
        )}
      </div>
    </dialog>
  );
}
