/** Pull the first JSON object or array out of a model reply (which may wrap it in prose or a code fence). */
export function parseJsonReply(text: string): unknown {
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/i);
  const body = (fenced ? fenced[1] : text).trim();
  try {
    return JSON.parse(body);
  } catch {
    /* fall through to the first balanced-looking span */
  }
  const start = body.search(/[[{]/);
  if (start < 0) throw new Error('no JSON in the reply');
  const open = body[start];
  const close = open === '{' ? '}' : ']';
  const end = body.lastIndexOf(close);
  if (end <= start) throw new Error('no JSON in the reply');
  return JSON.parse(body.slice(start, end + 1));
}

/** Plain strings from an unknown list, trimmed, non-empty, each at most `max` characters. */
export function stringList(v: unknown, max = 400): string[] {
  return Array.isArray(v)
    ? v.filter((x): x is string => typeof x === 'string').map((s) => s.trim().slice(0, max)).filter(Boolean)
    : [];
}
