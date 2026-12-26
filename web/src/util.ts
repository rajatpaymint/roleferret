/** Stable hue (0..359) for a company's monogram tile (stable hash). */
export function hue(name: string): number {
  const s = (name || '').trim().toLowerCase();
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360;
  return h;
}

export function monogram(name: string): string {
  const m = (name || '').trim().match(/[\p{L}\p{N}]/u);
  return m ? m[0].toUpperCase() : '?';
}

export function scoreClass(s: number): string {
  return s >= 80 ? 's-great' : s >= 70 ? 's-good' : s >= 60 ? 's-fair' : 's-low';
}

/** The URL itself when it is an http(s) link, otherwise null (never render javascript: or data: links). */
export function safeUrl(u: string | null | undefined): string | null {
  return typeof u === 'string' && /^https?:\/\//i.test(u.trim()) ? u.trim() : null;
}
