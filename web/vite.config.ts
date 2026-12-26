/// <reference types="vitest/config" />
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { defineConfig } from 'vite';

/** pipeline/features.py vocab_hash: sha1 of Python's json.dumps(vocab, ensure_ascii=False), first 12 hex
 * characters. json.dumps separates items with ", " (and keys with ": "); a vocab is a flat list of strings,
 * and JSON.stringify escapes a string the same way ensure_ascii=False does. */
function vocabHash(): string {
  const vocab: unknown = JSON.parse(readFileSync(new URL('../shared/vocab.json', import.meta.url), 'utf8'));
  if (!Array.isArray(vocab) || !vocab.every((t) => typeof t === 'string')) throw new Error('shared/vocab.json: expected a list of strings');
  const dumped = '[' + vocab.map((t) => JSON.stringify(t)).join(', ') + ']';
  return createHash('sha1').update(dumped, 'utf8').digest('hex').slice(0, 12);
}

// Preact via esbuild's automatic JSX runtime (no preset plugin needed).
// Relative base so the site works on GitHub Pages under any path or a custom domain.
export default defineConfig({
  base: './',
  define: { __VOCAB_HASH__: JSON.stringify(vocabHash()) },
  esbuild: { jsx: 'automatic', jsxImportSource: 'preact' },
  resolve: { alias: { react: 'preact/compat', 'react-dom': 'preact/compat' } },
  server: { fs: { allow: ['..'] } }, // shared/families.json and shared/vocab.json live outside web/
  build: { target: 'es2020', sourcemap: false },
  worker: { format: 'es' },
  test: { environment: 'node', include: ['src/**/*.test.ts'] },
});
