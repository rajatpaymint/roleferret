/**
 * Monthly token and cost tally in localStorage `rf.aiUsage`, plus the optional monthly cap. Costs are
 * estimates from PRICES below; the provider's own bill is the real figure.
 */
import { notifyAi } from './config';

/** US dollars per million tokens [input, output]. ESTIMATES: edit when prices change. A model that isn't
 * listed is costed at the most expensive listed rate, so the cap errs on the safe side. */
export const PRICES: Record<string, [number, number]> = {
  'claude-sonnet-5-5': [2, 10],
  'claude-haiku-5-5': [0.1, 0.5],
  'claude-opus-5-5': [4, 20],
  'gpt-5': [1.25, 10],
  'gpt-5-mini': [0.25, 2],
  mock: [0, 0],
};
const FALLBACK: [number, number] = Object.values(PRICES).reduce((a, b) => (b[0] + b[1] > a[0] + a[1] ? b : a));

export const USAGE_KEY = 'rf.aiUsage';

export interface Usage {
  /** YYYY-MM (local time) */
  month: string;
  inTokens: number;
  outTokens: number;
  /** estimated US dollars */
  cost: number;
  calls: number;
}

export function monthKey(d = new Date()): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

const num = (v: unknown) => {
  const n = Number(v);
  return Number.isFinite(n) && n >= 0 ? n : 0;
};

/** Coerce stored or imported usage into a valid Usage; a past month resets to zero. */
export function sanitizeUsage(raw: unknown): Usage {
  const month = monthKey();
  const zero: Usage = { month, inTokens: 0, outTokens: 0, cost: 0, calls: 0 };
  if (!raw || typeof raw !== 'object') return zero;
  const o = raw as Record<string, unknown>;
  if (o.month !== month) return zero;
  return { month, inTokens: num(o.inTokens), outTokens: num(o.outTokens), cost: num(o.cost), calls: num(o.calls) };
}

export function loadUsage(): Usage {
  try {
    const raw = localStorage.getItem(USAGE_KEY);
    return sanitizeUsage(raw ? JSON.parse(raw) : null);
  } catch {
    return sanitizeUsage(null);
  }
}

export function priceOf(model: string): [number, number] {
  return PRICES[model] || FALLBACK;
}

export function costOf(model: string, inTokens: number, outTokens: number): number {
  const [pi, po] = priceOf(model);
  return (inTokens * pi + outTokens * po) / 1e6;
}

export function recordUsage(model: string, inTokens: number, outTokens: number): void {
  const u = loadUsage();
  const next: Usage = {
    month: u.month,
    inTokens: u.inTokens + inTokens,
    outTokens: u.outTokens + outTokens,
    cost: u.cost + costOf(model, inTokens, outTokens),
    calls: u.calls + 1,
  };
  try {
    localStorage.setItem(USAGE_KEY, JSON.stringify(next));
  } catch {
    /* storage blocked */
  }
  notifyAi();
}

/** Import a backup's usage without lowering this month's tally: each figure is the larger of the two. A
 * backup from another month leaves the tally as it is. */
export function mergeUsage(imported: unknown): void {
  const cur = loadUsage();
  const imp = sanitizeUsage(imported);
  const next: Usage = {
    month: cur.month,
    inTokens: Math.max(cur.inTokens, imp.inTokens),
    outTokens: Math.max(cur.outTokens, imp.outTokens),
    cost: Math.max(cur.cost, imp.cost),
    calls: Math.max(cur.calls, imp.calls),
  };
  try {
    localStorage.setItem(USAGE_KEY, JSON.stringify(next));
  } catch {
    /* storage blocked */
  }
  notifyAi();
}

export function resetUsage(): void {
  try {
    localStorage.removeItem(USAGE_KEY);
  } catch {
    /* storage blocked */
  }
  notifyAi();
}

/** True when a cap is set and this month's estimated spend has reached it. */
export function capReached(cap: number): boolean {
  return cap > 0 && loadUsage().cost >= cap;
}

/** Rough token count for text (about 4 characters per token). */
export function estTokens(text: string): number {
  return Math.ceil(text.length / 4);
}

export function formatCost(usd: number): string {
  if (usd === 0) return '$0';
  if (usd < 0.01) return '< $0.01';
  return '$' + usd.toFixed(usd < 1 ? 3 : 2);
}
