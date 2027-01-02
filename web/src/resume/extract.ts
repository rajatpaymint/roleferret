/**
 * Local resume text extraction: pdf.js for PDF, mammoth for DOCX, both loaded on demand. Nothing leaves
 * the browser. Used by the rule-based analyzer (resume/analyze.ts) and the AI setup (ai/resume.ts).
 */

const MAX_FILE_BYTES = 10 * 1024 * 1024;

async function pdfText(buf: ArrayBuffer): Promise<string> {
  const [pdfjs, worker] = await Promise.all([import('pdfjs-dist'), import('pdfjs-dist/build/pdf.worker.min.mjs?url')]);
  pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
  const task = pdfjs.getDocument({ data: new Uint8Array(buf) });
  const doc = await task.promise;
  try {
    const pages: string[] = [];
    for (let n = 1; n <= Math.min(doc.numPages, 10); n++) {
      const page = await doc.getPage(n);
      const content = await page.getTextContent();
      let line = '';
      const lines: string[] = [];
      for (const item of content.items as { str?: string; hasEOL?: boolean }[]) {
        if (typeof item.str !== 'string') continue;
        line += item.str;
        if (item.hasEOL) (lines.push(line), (line = ''));
        else if (item.str && !item.str.endsWith(' ')) line += ' ';
      }
      if (line) lines.push(line);
      pages.push(lines.map((l) => l.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n'));
    }
    return pages.join('\n\n');
  } finally {
    void task.destroy();
  }
}

async function docxText(buf: ArrayBuffer): Promise<string> {
  const mod: any = await import('mammoth');
  const mammoth = mod.default ?? mod;
  const r = await mammoth.extractRawText({ arrayBuffer: buf });
  return String(r?.value || '');
}

/** Text of a PDF or DOCX resume, read locally. */
export async function extractText(file: File): Promise<string> {
  if (file.size > MAX_FILE_BYTES) throw new Error('This file is over 10 MB. Try a smaller PDF or DOCX.');
  const name = file.name.toLowerCase();
  const buf = await file.arrayBuffer();
  let text: string;
  try {
    if (name.endsWith('.pdf') || file.type === 'application/pdf') text = await pdfText(buf);
    else if (name.endsWith('.docx')) text = await docxText(buf);
    else throw new Error('Choose a PDF or a DOCX file.');
  } catch (e) {
    if (e instanceof Error && /Choose a PDF/.test(e.message)) throw e;
    throw new Error("Couldn't read this file. Try saving it again as PDF or DOCX.");
  }
  text = text.replace(/\r/g, '').replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
  if (text.length < 80) throw new Error('Found almost no text in this file. A scanned resume needs to be saved with selectable text.');
  return text;
}
