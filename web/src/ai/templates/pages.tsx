/** Print-styled resume and cover-letter pages (A4, one page each) and the dedicated print view. */
import { render } from 'preact';
import type { Draft } from '../types';
import './print.css';

export function ResumePage({ draft }: { draft: Draft }) {
  const r = draft.resume;
  return (
    <article class="print-page resume-page">
      {r.name && <h1>{r.name}</h1>}
      {r.tagline && <p class="tagline">{r.tagline}</p>}
      {r.summary && <p class="summary">{r.summary}</p>}
      {r.sections.map((s, i) => (
        <section key={i}>
          {s.heading && <h2>{s.heading}</h2>}
          <ul>
            {s.bullets.map((b, j) => (
              <li key={j}>{b}</li>
            ))}
          </ul>
        </section>
      ))}
    </article>
  );
}

export function CoverPage({ draft }: { draft: Draft }) {
  return (
    <article class="print-page cover-page">
      {draft.resume.name && <p class="from">{draft.resume.name}</p>}
      <p class="date">{new Date().toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })}</p>
      {draft.cover.paragraphs.map((p, i) => (
        <p key={i}>{p}</p>
      ))}
    </article>
  );
}

export type PageKind = 'resume' | 'cover';

/**
 * Print one page through the browser's dialog ("Save as PDF"). The page renders into its own host at the
 * end of <body>; while printing, everything else is hidden. Text that would spill past one A4 page is set
 * a little smaller first.
 */
export function printPage(kind: PageKind, draft: Draft): void {
  const host = document.createElement('div');
  host.className = 'print-host';
  document.body.appendChild(host);
  render(kind === 'resume' ? <ResumePage draft={draft} /> : <CoverPage draft={draft} />, host);
  const page = host.firstElementChild as HTMLElement | null;
  if (page) {
    for (const cls of ['dense', 'denser']) {
      if (page.scrollHeight <= page.clientHeight + 1) break;
      page.classList.add(cls);
    }
  }
  let done = false;
  const cleanup = () => {
    if (done) return;
    done = true;
    document.body.classList.remove('printing');
    render(null, host);
    host.remove();
    window.removeEventListener('afterprint', cleanup);
  };
  window.addEventListener('afterprint', cleanup);
  document.body.classList.add('printing');
  window.print();
  setTimeout(cleanup, 1000);
}
