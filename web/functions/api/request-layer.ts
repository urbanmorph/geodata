// POST /api/request-layer: the one form on /docs for three kinds of message (owner, 2026-12-04):
//   new      a layer bharatlas does not have (/take-part#request). Free: the owner checks an open source allows any use.
//   support  one or more current layers (/take-part#support): Rs 1,000 a layer for a year, credited "Supported by
//            <name>"; any number of supporters per layer. layers lists their ids.
//   grant    an institution funding maintainership or development (/take-part#grants): what, and the organisation.
// Saved with a reference, or refused with nothing kept. Nothing is paid here: the owner writes back by email
// (the ops dashboard lists what waits). The email is for that reply only, never sent back or shown, and is
// cleared 12 months after the message (CI housekeeping).
import type { Env } from './_middleware';
import { verifyTurnstile } from '../lib/turnstile';
import { checkRateLimit } from '../lib/ratelimit';
import { json } from '../lib/http';
import { EMAIL, ipHashFor, nanoid, submitterSalt } from '../lib/submit-helpers';
import { SUPPORT_COST } from '../../../shared/requested-by.mjs';

const LIMITS = { what: 2000, place: 200, source: 500, name: 80, email: 200, q: 200 } as const;
const LAYER_ID = /^[a-z0-9_]{1,80}$/;
const MAX_LAYERS = 50;
const KINDS = ['new', 'support', 'grant'] as const;
type Kind = typeof KINDS[number];

export type LayerRequest = {
  kind: Kind; what: string; place: string; source: string; credit_name: string; email: string; query: string;
  layers: string[];
};

type Field = keyof typeof LIMITS | 'kind' | 'layers';
const text = (body: Record<string, unknown>, f: string) => (typeof body[f] === 'string' ? (body[f] as string).trim() : '');
const bad = (field: Field, error: string) => ({ ok: false as const, field, error });

/** The request's fields, trimmed and checked, or the first field that is wrong. An older page sends a single
 *  support: <id> and no kind; that is a support request for that layer. */
export function validateRequest(body: Record<string, unknown>):
  { ok: true; value: LayerRequest } | { ok: false; field: Field; error: string } {
  for (const f of Object.keys(LIMITS) as (keyof typeof LIMITS)[]) {
    if (text(body, f).length > LIMITS[f]) return bad(f, `${f} is longer than ${LIMITS[f]} characters`);
  }
  const legacy = text(body, 'support');
  const kind = (text(body, 'kind') || (legacy ? 'support' : 'new')) as Kind;
  if (!KINDS.includes(kind)) return bad('kind', 'choose what you would like');
  let layers: string[] = [];
  if (kind === 'support') {
    const raw = body.layers ?? (legacy ? [legacy] : []);
    if (!Array.isArray(raw)) return bad('layers', 'choose layers from the list');
    layers = [...new Set(raw.map((x) => (typeof x === 'string' ? x.trim() : '')))];
    if (!layers.length) return bad('layers', 'choose at least one layer to support');
    if (layers.length > MAX_LAYERS) return bad('layers', `choose at most ${MAX_LAYERS} layers; for more, ask about a grant`);
    if (!layers.every((l) => LAYER_ID.test(l))) return bad('layers', 'choose layers from the list');
  } else if (!text(body, 'what')) {
    return bad('what', kind === 'grant' ? 'say what you would like to fund' : 'say what layer you need');
  }
  if (kind === 'grant' && !text(body, 'name')) return bad('name', 'say which organisation this is');
  // The credit is required (owner, 2026-12-09): a name, organisation or handle, or "anonymous" for none.
  if (!text(body, 'name')) return bad('name', 'say how to credit you: a name, a handle, or anonymous');
  if (!EMAIL.test(text(body, 'email'))) return bad('email', 'an email address is needed for our reply');
  const support = kind === 'support';
  return { ok: true, value: {
    kind, what: support ? '' : text(body, 'what'), place: kind === 'new' ? text(body, 'place') : '',
    source: kind === 'new' ? text(body, 'source') : '', credit_name: text(body, 'name'), email: text(body, 'email'),
    query: kind === 'new' ? text(body, 'q') : '', layers,
  } };
}

const rupees = (n: number) => `Rs ${n.toLocaleString('en-IN')}`;

/** What the sender is told next. */
export function nextStep(r: LayerRequest): string {
  if (r.kind === 'support') {
    return `Thanks. We'll reply within 7 days with the UPI details for ${rupees(r.layers.length * SUPPORT_COST)} ` +
      `(${rupees(SUPPORT_COST)} a layer for a year). The credit goes up when it arrives.`;
  }
  if (r.kind === 'grant') return "Thanks. We'll write back within 7 days.";
  return "Request received. We'll reply within 7 days to say whether we can build it. It's free.";
}

export const onRequestPost: PagesFunction<Env> = async (ctx) => {
  let body: Record<string, unknown>;
  try {
    body = (await ctx.request.json()) as Record<string, unknown>;
  } catch {
    return json(400, { error: 'send the request as JSON' });
  }
  if (!(await verifyTurnstile(body.turnstile_token as string, ctx.env.TURNSTILE_SECRET || ''))) {
    return json(403, { error: 'the verification check failed; reload the page and try again' });
  }
  const v = validateRequest(body);
  if (!v.ok) return json(400, { error: v.error, field: v.field });
  const ipHash = await ipHashFor(ctx.request, submitterSalt(ctx.env));
  const rate = await checkRateLimit(ctx.env.DB, ipHash);
  if (!rate.ok) return json(429, { error: 'too many requests from here; try again later' }, { 'retry-after': String(rate.retryAfter) });
  const reference = `req_${nanoid(10)}`;
  const r = v.value;
  try {
    await ctx.env.DB.prepare(
      `INSERT INTO layer_requests (id, created_at, kind, what, place, source, credit_name, email, query, ip_hash, support_layer)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    ).bind(reference, new Date().toISOString(), r.kind, r.what, r.place, r.source, r.credit_name, r.email, r.query, ipHash,
      r.layers.join(' ')).run();
  } catch (e) {
    console.error('request-layer insert failed', (e as Error).message);
    return json(500, { error: "we couldn't save your request, and nothing was kept; please try again" });
  }
  return json(201, { reference, message: nextStep(r) });
};
