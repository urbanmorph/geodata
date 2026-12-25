// POST /api/challenge: the forms on /challenge. A problem from a CSO, a solution, or a note on a problem (a question,
// or "I am working on this"). Saved with a reference, or refused with nothing kept. Nothing is published from here:
// we read each one, and add what we accept to web/challenge.json by hand. Rows are deleted after 12 months (ci.yml).
import type { Env } from './_middleware';
import { verifyTurnstile } from '../lib/turnstile';
import { checkRateLimit, refundRateLimit } from '../lib/ratelimit';
import { json, logFailure, logOutcome } from '../lib/http';
import { ipHashFor, nanoid, submitterSalt } from '../lib/submit-helpers';
import { AGREED_TEXT, check, NEEDS, type Kind } from '../../../shared/challenge';

const PREFIX: Record<Kind, string> = { problem: 'prb', solution: 'sol', note: 'nte' };
/** More than the other forms, with a count of its own: a workshop sends many from one connection. Turnstile stops scripts. */
const LIMITS = { hour: 30, day: 100 };

export const onRequestPost: PagesFunction<Env> = async (ctx) => {
  const refuse = (status: number, reason: string, error: string, field?: string, headers?: Record<string, string>) => {
    logOutcome('challenge', { outcome: status >= 500 ? 'failed' : 'rejected', status, reason, ...(field && { field }) });
    return json(status, { error, ...(field && { field }) }, headers);
  };
  const body = (await ctx.request.json().catch(() => null)) as Record<string, unknown> | null;
  if (!body || typeof body !== 'object' || Array.isArray(body)) return refuse(400, 'not_json', 'Send the form as JSON.');
  if (!(await verifyTurnstile(body.turnstile_token as string, ctx.env.TURNSTILE_SECRET || ''))) {
    return refuse(403, 'turnstile', 'The check that you are a person did not work. Reload the page and try again.');
  }
  const c = check(body);
  if (!c.ok) return refuse(400, 'invalid', c.error, c.field);

  const db = ctx.env.DB;
  const key = body.client_key as string;
  const { name, org = '', contact, ...details } = c.value;
  if (c.kind === 'problem') details.need = NEEDS[Number(details.need)][0];
  if (c.kind === 'solution') details.agreed_text = AGREED_TEXT;

  // One client_key per form fill. A second send (a lost reply, a double tap) keeps one row and its reference, and saves
  // what was corrected in between, as long as nobody has read the row yet.
  const saved = () => db.prepare('SELECT id FROM challenge_entries WHERE client_key = ?').bind(key.trim()).first<{ id: string }>();
  let rateKey = '';
  let counted = false;
  try {
    const ipHash = await ipHashFor(ctx.request, submitterSalt(ctx.env));
    if (!(await saved())) {
      rateKey = `challenge:${ipHash}`;
      const rate = await checkRateLimit(db, rateKey, undefined, LIMITS);
      if (!rate.ok) return refuse(429, 'rate_limit', 'Many forms have come from your internet connection. Please try again later.', undefined, { 'retry-after': String(rate.retryAfter) });
      counted = true;
    }
    await db.prepare(
      `INSERT INTO challenge_entries (id, created_at, kind, details, name, org, contact, client_key, ip_hash)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
       ON CONFLICT (client_key) DO UPDATE SET details = excluded.details, name = excluded.name, org = excluded.org, contact = excluded.contact
       WHERE status = 'new' AND kind = excluded.kind`,
    ).bind(`${PREFIX[c.kind]}_${nanoid(10)}`, new Date().toISOString(), c.kind, JSON.stringify(details), name, org, contact, key.trim(), ipHash).run();
    const row = await saved();
    if (!row) throw new Error('no row after the insert');
    logOutcome('challenge', { outcome: 'saved', status: 201, kind: c.kind });
    return json(201, { reference: row.id });
  } catch (e) {
    console.error('challenge save failed:', (e as Error).message);
    if (counted) await refundRateLimit(db, rateKey).catch(logFailure('challenge rate refund'));
    return refuse(500, 'save', 'We could not save this. Please try again.');
  }
};
