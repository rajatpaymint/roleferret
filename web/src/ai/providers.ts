/**
 * Calls go straight from the browser to the provider the visitor chose; no RoleFerret server is involved.
 * complete() returns the reply text and token usage, records usage, and enforces the monthly cap. Every
 * failure is an AiError with a plain-language message that never contains the key.
 */
import { getKey, loadSettings, mockMode, modelsFor, type Provider } from './config';
import { capReached, recordUsage } from './usage';

export type Task = 'test' | 'resume' | 'draft' | 'truth' | 'smart';

export interface Message {
  role: 'user' | 'assistant';
  content: string;
}

export interface CompleteRequest {
  /** which job this is (the dev mock uses it to pick a canned reply) */
  task: Task;
  system: string;
  messages: Message[];
  /** 'draft' or 'check' picks the configured model; any other string is a model id */
  model: 'draft' | 'check' | string;
  maxTokens: number;
  /** Opt in to low reasoning effort (OpenAI `reasoning_effort`, Anthropic `output_config.effort`) where the
   * model supports it. If the provider rejects the parameter, the call is retried once without it. */
  effort?: 'low';
}

export interface CompleteResult {
  text: string;
  usage: { inTokens: number; outTokens: number };
  model: string;
}

export type AiErrorKind = 'nokey' | 'cap' | 'auth' | 'rate' | 'network' | 'provider' | 'format';

export class AiError extends Error {
  constructor(
    public kind: AiErrorKind,
    message: string,
  ) {
    super(message);
    this.name = 'AiError';
  }
}

const ENDPOINT: Record<Provider, string> = {
  anthropic: 'https://api.anthropic.com/v1/messages',
  openai: 'https://api.openai.com/v1/chat/completions',
};

const NAME: Record<Provider, string> = { anthropic: 'Anthropic', openai: 'OpenAI' };

/** Remove anything key-like from provider text before it reaches the UI. */
function redact(text: string, key: string): string {
  let t = text.slice(0, 300);
  if (key) t = t.split(key).join('[key]');
  return t.replace(/\b(sk|key)-[A-Za-z0-9_*.-]{6,}/g, '[key]');
}

async function providerMessage(res: Response, key: string): Promise<string> {
  try {
    const body = await res.json();
    const m = body?.error?.message;
    return typeof m === 'string' ? redact(m, key) : '';
  } catch {
    return '';
  }
}

async function errorFor(res: Response, provider: Provider, key: string): Promise<AiError> {
  const who = NAME[provider];
  if (res.status === 401 || res.status === 403)
    return new AiError('auth', `${who} didn't accept this key (HTTP ${res.status}). Check it in Settings.`);
  if (res.status === 429) return new AiError('rate', `${who} is rate-limiting this key or it's out of credit (HTTP 429). Wait a minute and try again.`);
  const detail = await providerMessage(res, key);
  if (res.status === 404) return new AiError('provider', `${who} doesn't know this model (HTTP 404). Check the model names in Settings.${detail ? ' ' + detail : ''}`);
  return new AiError('provider', `${who} returned an error (HTTP ${res.status}).${detail ? ' ' + detail : ''}`);
}

/** Whether to send a low reasoning-effort setting to this model: OpenAI reasoning models, and Claude models
 * other than the older families that lack it. A 400 about the parameter falls back to a call without it. */
export function supportsEffort(provider: Provider, model: string): boolean {
  const m = model.toLowerCase();
  if (provider === 'openai') return /^(gpt-5|o\d)/.test(m);
  return m.startsWith('claude-') && !/^claude-(instant|2|3)|^claude-((sonnet|haiku)-4(-[0-5])?|opus-4(-[01])?)(-\d{8})?$/.test(m);
}

function body(provider: Provider, req: CompleteRequest, model: string, effort: boolean): unknown {
  if (provider === 'anthropic')
    return {
      model,
      max_tokens: req.maxTokens,
      system: req.system,
      messages: req.messages,
      ...(effort ? { output_config: { effort: 'low' } } : {}),
    };
  return {
    model,
    max_completion_tokens: req.maxTokens,
    messages: [{ role: 'system', content: req.system }, ...req.messages],
    ...(effort ? { reasoning_effort: 'low' } : {}),
  };
}

/** True when a 400 reply blames the effort parameter. Reads a clone, so the response stays readable. */
async function rejectsEffort(res: Response): Promise<boolean> {
  if (res.status !== 400) return false;
  try {
    return /reasoning_effort|output_config|effort/i.test(await res.clone().text());
  } catch {
    return false;
  }
}

function parse(provider: Provider, data: any): { text: string; inTokens: number; outTokens: number; refused?: boolean } {
  if (provider === 'anthropic') {
    const blocks: any[] = Array.isArray(data?.content) ? data.content : [];
    const text = blocks.filter((b) => b?.type === 'text' && typeof b.text === 'string').map((b) => b.text).join('');
    return {
      text,
      inTokens: Number(data?.usage?.input_tokens) || 0,
      outTokens: Number(data?.usage?.output_tokens) || 0,
      refused: data?.stop_reason === 'refusal',
    };
  }
  const text = data?.choices?.[0]?.message?.content;
  return {
    text: typeof text === 'string' ? text : '',
    inTokens: Number(data?.usage?.prompt_tokens) || 0,
    outTokens: Number(data?.usage?.completion_tokens) || 0,
  };
}

export async function complete(req: CompleteRequest): Promise<CompleteResult> {
  const settings = loadSettings();
  if (capReached(settings.cap))
    throw new AiError('cap', `You've reached your monthly AI cap of $${settings.cap}. Raise or clear it in Settings.`);
  const models = modelsFor(settings);
  const mock = mockMode();
  // The literal check lets production builds drop the mock module.
  if ((import.meta.env.DEV || import.meta.env.VITE_MOCKAI === '1') && mock) {
    const { mockComplete } = await import('./mock');
    const r = await mockComplete(req, mock);
    recordUsage('mock', r.usage.inTokens, r.usage.outTokens);
    return r;
  }
  const model = req.model === 'draft' ? models.draft : req.model === 'check' ? models.check : req.model;
  const key = getKey();
  if (!key) throw new AiError('nokey', 'Add an AI key in Settings first.');
  const provider = settings.provider;
  const headers: Record<string, string> =
    provider === 'anthropic'
      ? {
          'content-type': 'application/json',
          'x-api-key': key,
          'anthropic-version': '2023-06-01',
          'anthropic-dangerous-direct-browser-access': 'true',
        }
      : { 'content-type': 'application/json', authorization: `Bearer ${key}` };
  const send = async (effort: boolean): Promise<Response> => {
    try {
      return await fetch(ENDPOINT[provider], { method: 'POST', headers, body: JSON.stringify(body(provider, req, model, effort)) });
    } catch {
      throw new AiError('network', `Couldn't reach ${NAME[provider]}. Check your connection (or an ad blocker) and try again.`);
    }
  };
  const effort = req.effort === 'low' && supportsEffort(provider, model);
  let res = await send(effort);
  if (effort && (await rejectsEffort(res))) res = await send(false);
  if (!res.ok) throw await errorFor(res, provider, key);
  let data: unknown;
  try {
    data = await res.json();
  } catch {
    throw new AiError('format', `${NAME[provider]} sent a reply that couldn't be read.`);
  }
  const out = parse(provider, data);
  recordUsage(model, out.inTokens, out.outTokens);
  if (out.refused) throw new AiError('provider', `${NAME[provider]} declined this request.`);
  if (!out.text.trim()) throw new AiError('format', `${NAME[provider]} sent an empty reply. Try again, or raise the limit by choosing another model.`);
  return { text: out.text, usage: { inTokens: out.inTokens, outTokens: out.outTokens }, model };
}

/** A tiny call to check the key works. */
export async function testKey(): Promise<string> {
  const r = await complete({
    task: 'test',
    system: 'Reply with the single word OK.',
    messages: [{ role: 'user', content: 'Say OK.' }],
    model: 'check',
    maxTokens: 512,
  });
  return r.model;
}

/** A message for any thrown value, safe to show. */
export function errorText(e: unknown): string {
  if (e instanceof AiError) return e.message;
  return 'Something went wrong with the AI call. Try again.';
}
