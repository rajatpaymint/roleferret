/**
 * AI settings (provider, models, monthly cap) and the visitor's own API key. Settings live in localStorage
 * `rf.ai` and never hold the key. The key lives in sessionStorage by default, or in localStorage only when
 * the visitor ticks "Remember on this device". The key is never logged, exported or put in an error message.
 *
 * This module is small on purpose: pages import it to decide whether AI buttons are enabled. The network
 * code (providers.ts) is loaded only when a call is made.
 */
import { useEffect, useState } from 'preact/hooks';

export type Provider = 'anthropic' | 'openai';

export const PROVIDERS: { id: Provider; label: string }[] = [
  { id: 'anthropic', label: 'Anthropic (Claude)' },
  { id: 'openai', label: 'OpenAI' },
];

export const DEFAULT_MODELS: Record<Provider, { draft: string; check: string }> = {
  anthropic: { draft: 'claude-sonnet-5-5', check: 'claude-haiku-5-5' },
  openai: { draft: 'gpt-5', check: 'gpt-5-mini' },
};

export interface AiSettings {
  provider: Provider;
  /** model overrides; empty means the provider default */
  draftModel: string;
  checkModel: string;
  /** monthly cap in US dollars; 0 means no cap */
  cap: number;
}

const SETTINGS_KEY = 'rf.ai';
const KEY_KEY = 'rf.aiKey';
export const PROFILE_DOC_KEY = 'rf.profileDoc';
export const NO_KEY_HINT = 'Add an AI key in Settings to unlock';
export const NO_PROFILE_HINT = 'Add your profile in Settings, or start from your resume, to unlock';

const DEFAULTS: AiSettings = { provider: 'anthropic', draftModel: '', checkModel: '', cap: 0 };

const listeners = new Set<() => void>();
function emit() {
  listeners.forEach((l) => l());
}

function read(store: 'local' | 'session', key: string): string | null {
  try {
    return (store === 'local' ? localStorage : sessionStorage).getItem(key);
  } catch {
    return null;
  }
}

function write(store: 'local' | 'session', key: string, value: string | null) {
  try {
    const s = store === 'local' ? localStorage : sessionStorage;
    if (value === null) s.removeItem(key);
    else s.setItem(key, value);
  } catch {
    /* storage blocked */
  }
}

const isProvider = (v: unknown): v is Provider => v === 'anthropic' || v === 'openai';
const modelStr = (v: unknown) => (typeof v === 'string' ? v.trim().slice(0, 80) : '');

export function sanitizeSettings(raw: unknown): AiSettings {
  if (!raw || typeof raw !== 'object') return { ...DEFAULTS };
  const o = raw as Record<string, unknown>;
  const cap = Number(o.cap);
  return {
    provider: isProvider(o.provider) ? o.provider : DEFAULTS.provider,
    draftModel: modelStr(o.draftModel),
    checkModel: modelStr(o.checkModel),
    cap: Number.isFinite(cap) && cap > 0 ? Math.min(cap, 10000) : 0,
  };
}

export function loadSettings(): AiSettings {
  try {
    const raw = read('local', SETTINGS_KEY);
    return sanitizeSettings(raw ? JSON.parse(raw) : null);
  } catch {
    return { ...DEFAULTS };
  }
}

export function saveSettings(s: AiSettings): void {
  write('local', SETTINGS_KEY, JSON.stringify(sanitizeSettings(s)));
  emit();
}

export function modelsFor(s: AiSettings): { draft: string; check: string } {
  const d = DEFAULT_MODELS[s.provider];
  return { draft: s.draftModel || d.draft, check: s.checkModel || d.check };
}

// ---- key ----

/** The stored key, or '' when none. Never log or display this. */
export function getKey(): string {
  return read('session', KEY_KEY) || read('local', KEY_KEY) || '';
}

export function isRemembered(): boolean {
  return !!read('local', KEY_KEY);
}

export function setKey(key: string, remember: boolean): void {
  const k = key.trim();
  write('session', KEY_KEY, remember || !k ? null : k);
  write('local', KEY_KEY, remember && k ? k : null);
  emit();
}

export function forgetKey(): void {
  write('session', KEY_KEY, null);
  write('local', KEY_KEY, null);
  emit();
}

/** Last four characters only, for "Key saved (…abcd)". */
export function keyHint(): string {
  const k = getKey();
  return k ? '…' + k.slice(-4) : '';
}

// ---- dev-only mock provider (?mockai=1) ----

/** True when the mock provider can be used: dev server, or a build made with VITE_MOCKAI=1. Production
 * builds without that flag drop the mock entirely. */
export const MOCK_ALLOWED = import.meta.env.DEV || import.meta.env.VITE_MOCKAI === '1';

/** '1' (works), '401', '429' or 'net' (simulated failures), or '' when the mock is off. */
export function mockMode(): string {
  if (!MOCK_ALLOWED || typeof location === 'undefined') return '';
  const v = new URLSearchParams(location.search).get('mockai') || '';
  return ['1', '401', '429', 'net'].includes(v) ? v : '';
}

// ---- profile document ----

export const PROFILE_DOC_MAX = 30000;

export function getProfileDoc(): string {
  return read('local', PROFILE_DOC_KEY) || '';
}

export function setProfileDoc(doc: string): void {
  const d = doc.slice(0, PROFILE_DOC_MAX);
  write('local', PROFILE_DOC_KEY, d.trim() ? d : null);
  emit();
}

// ---- reactive view ----

export interface AiState {
  settings: AiSettings;
  hasKey: boolean;
  /** the mock provider is active */
  mock: boolean;
  hasProfileDoc: boolean;
}

function snapshot(): AiState {
  const mock = !!mockMode();
  return { settings: loadSettings(), hasKey: mock || !!getKey(), mock, hasProfileDoc: !!getProfileDoc().trim() };
}

/** AI settings and key presence, re-rendering when they change (here or in another tab). */
export function useAi(): AiState {
  const [s, setS] = useState(snapshot);
  useEffect(() => {
    const l = () => setS(snapshot());
    listeners.add(l);
    const onStorage = (e: StorageEvent) => {
      if (e.key === null || e.key === SETTINGS_KEY || e.key === KEY_KEY || e.key === PROFILE_DOC_KEY) l();
    };
    window.addEventListener('storage', onStorage);
    return () => {
      listeners.delete(l);
      window.removeEventListener('storage', onStorage);
    };
  }, []);
  return s;
}

/** Notify useAi() subscribers (after a usage change). */
export function notifyAi(): void {
  emit();
}

/** Settings → Reset everything. */
export function clearAi(): void {
  forgetKey();
  write('local', SETTINGS_KEY, null);
  write('local', PROFILE_DOC_KEY, null);
  emit();
}
