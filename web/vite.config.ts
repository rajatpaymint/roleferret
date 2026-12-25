/// <reference types="vitest/config" />
import { defineConfig } from 'vite';

// Preact via esbuild's automatic JSX runtime (no preset plugin needed).
// Relative base so the site works on GitHub Pages under any path or a custom domain.
export default defineConfig({
  base: './',
  esbuild: { jsx: 'automatic', jsxImportSource: 'preact' },
  resolve: { alias: { react: 'preact/compat', 'react-dom': 'preact/compat' } },
  server: { fs: { allow: ['..'] } }, // shared/families.json and shared/vocab.json live outside web/
  build: { target: 'es2020', sourcemap: false },
  worker: { format: 'es' },
  test: { environment: 'node', include: ['src/**/*.test.ts'] },
});
