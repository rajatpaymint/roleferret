/** DOCX downloads of the resume and cover letter, built in the browser with the docx package. */
import type { Draft } from './types';

export async function downloadDocx(kind: 'resume' | 'cover', draft: Draft, company: string): Promise<void> {
  const { Document, Packer, Paragraph, TextRun, HeadingLevel } = await import('docx');
  const r = draft.resume;
  const children: InstanceType<typeof Paragraph>[] = [];
  const font = 'Calibri';
  if (kind === 'resume') {
    if (r.name) children.push(new Paragraph({ children: [new TextRun({ text: r.name, bold: true, size: 40, font })], spacing: { after: 60 } }));
    if (r.tagline) children.push(new Paragraph({ children: [new TextRun({ text: r.tagline, bold: true, color: '3D4250', size: 23, font })], spacing: { after: 160 } }));
    if (r.summary) children.push(new Paragraph({ children: [new TextRun({ text: r.summary, size: 21, font })], spacing: { after: 160 } }));
    for (const s of r.sections) {
      if (s.heading)
        children.push(
          new Paragraph({
            heading: HeadingLevel.HEADING_2,
            children: [new TextRun({ text: s.heading.toUpperCase(), bold: true, size: 19, color: '3D4250', font })],
            spacing: { before: 200, after: 80 },
          }),
        );
      for (const b of s.bullets) children.push(new Paragraph({ bullet: { level: 0 }, children: [new TextRun({ text: b, size: 21, font })], spacing: { after: 40 } }));
    }
  } else {
    if (r.name) children.push(new Paragraph({ children: [new TextRun({ text: r.name, bold: true, size: 26, font })] }));
    children.push(
      new Paragraph({
        children: [new TextRun({ text: new Date().toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' }), size: 21, font, color: '555B6B' })],
        spacing: { after: 320 },
      }),
    );
    for (const p of draft.cover.paragraphs) {
      const lines = p.split('\n');
      children.push(
        new Paragraph({
          children: lines.map((text, i) => new TextRun({ text, size: 22, font, break: i ? 1 : undefined })),
          spacing: { after: 200 },
        }),
      );
    }
  }
  const doc = new Document({
    sections: [{ properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1000, bottom: 1000, left: 1100, right: 1100 } } }, children }],
  });
  const blob = await Packer.toBlob(doc);
  const slug = (company || 'job').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40) || 'job';
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${kind === 'resume' ? 'resume' : 'cover-letter'}-${slug}.docx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
