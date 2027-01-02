/** The resume drop zone, shared by the homepage and the /resume page. Reads the file in the browser and
 * hands back the rule-based analysis; the text itself is dropped. */
import { useState } from 'preact/hooks';
import type { ResumeAnalysis } from '../resume/analyze';

export interface ReadResume {
  name: string;
  a: ResumeAnalysis;
}

/** An analysis read on the homepage, waiting for the /resume page to show it (memory only, never stored). */
let pending: ReadResume | null = null;
export function takePendingResume(): ReadResume | null {
  const p = pending;
  pending = null;
  return p;
}
export function setPendingResume(r: ReadResume): void {
  pending = r;
}

export function ResumeDrop({ onRead, compact }: { onRead: (r: ReadResume) => void; compact?: boolean }) {
  const [reading, setReading] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [drag, setDrag] = useState(false);

  const pick = async (file: File | undefined) => {
    if (!file || reading) return;
    setReading(file.name);
    setError('');
    try {
      const [{ extractText }, { analyzeResume }] = await Promise.all([import('../resume/extract'), import('../resume/analyze')]);
      const text = await extractText(file);
      onRead({ name: file.name, a: analyzeResume(text) });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't read this file.");
    } finally {
      setReading(null);
    }
  };

  return (
    <div>
      <label
        class={'drop-zone' + (compact ? ' compact' : '') + (drag ? ' over' : '') + (reading ? ' busy' : '')}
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
          disabled={!!reading}
          onChange={(e) => {
            const input = e.target as HTMLInputElement;
            void pick(input.files?.[0]);
            input.value = '';
          }}
        />
        <span class="drop-icon" aria-hidden="true">{reading ? '⏳' : '📄'}</span>
        {reading ? (
          <b>Reading {reading}…</b>
        ) : (
          <>
            <span class="btn primary drop-btn">Upload your resume</span>
            <span class="meta">or drop it here · PDF or Word (.docx)</span>
          </>
        )}
      </label>
      {error && <div class="notice err" role="alert">{error}</div>}
    </div>
  );
}
