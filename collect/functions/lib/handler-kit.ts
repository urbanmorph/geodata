// What the collect handlers share: the logged-attempt wrapper, refusals that log
// their gate, the captcha gate, background work that logs its failures, and the
// contributor-name rule.

import type { Env } from '../types';
import { json, bad } from './http';
import { deferLog, type CollectAttempt, type CollectEvent } from './collect-log';
import { nanoid, verifyTurnstile } from './reuse';
import { logFailure } from '../../../web/functions/lib/http';

/** ctx.waitUntil, passed down so work can outlive the response. */
export type Defer = (p: Promise<unknown>) => void;

/** Work that runs after the answer (enrichment, notes, cleanup, caching): never
 *  fails the request, and a failure goes to the Worker log as
 *  "collect bg <what> failed". Kept alive by `defer`, or awaited without it. */
export async function background(defer: Defer | undefined, what: string, work: Promise<unknown>): Promise<void> {
  const task = work.catch(logFailure(`collect bg ${what}`));
  if (defer) defer(task); else await task;
}

type AttemptLog = (row: Omit<CollectAttempt, 'event' | 'collection_id' | 'attempt_id' | 'duration_ms' | 'ip_hash'>) => void;
/** Problems a refusal can list (edit form: how many points, and why). */
type Problems = Array<{ reason: string; count: number }>;
export type AttemptRefuse = (status: number, gate: string, error: string, extra?: { problems?: Problems }) => Response;
export type Attempt = { attemptId: string; log: AttemptLog; refuse: AttemptRefuse };

export const reasonList = (rs: Problems): string => rs.map((r) => `${r.reason} (${r.count})`).join('; ');

/** One logged admin write (edit form, import, publish): a reference (att_...)
 *  returned with every answer, a log that stamps each row with it and the time
 *  since `started`, a refuse that logs its gate (and any problems it lists), and
 *  an unexpected exception logged with its stack and answered as a 500 saying
 *  `failMsg`, not left to the router. */
export async function withAttempt(
  defer: Defer | undefined, env: Env, event: CollectEvent, id: string,
  { started, ip_hash }: { started: number; ip_hash?: string },
  failMsg: string, run: (a: Attempt) => Promise<Response>,
): Promise<Response> {
  const attemptId = `att_${nanoid(10)}`;
  const log: AttemptLog = (row) => deferLog(defer, env.DB, {
    ...row, event, collection_id: id, attempt_id: attemptId, duration_ms: Date.now() - started, ...(ip_hash === undefined ? {} : { ip_hash }),
  });
  const refuse: AttemptRefuse = (status, gate, error, extra = {}) => {
    log({ outcome: 'rejected', gate, reason: error, ...(extra.problems ? { detail: reasonList(extra.problems) } : {}) });
    return json(status, { error, ...extra, attempt_id: attemptId });
  };
  try {
    return await run({ attemptId, log, refuse });
  } catch (e) {
    const err = e as Error;
    log({ outcome: 'rejected', gate: 'internal', reason: 'unexpected server error', step: 'internal', detail: err.stack || err.message });
    return json(500, { error: failMsg, attempt_id: attemptId });
  }
}

/** A refusal that logs its gate (and reason, when given) before answering. */
export const rejecter = (defer: Defer | undefined, env: Env, base: Pick<CollectAttempt, 'event' | 'ip_hash' | 'collection_id'>) =>
  (status: number, gate: string, error: string, reason?: string): Response => {
    deferLog(defer, env.DB, { ...base, outcome: 'rejected', gate, reason });
    return bad(status, error);
  };
export type Rejecter = ReturnType<typeof rejecter>;

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]']);
let warnedNoTurnstile = false;

/** Turnstile, failing closed: the refusal to send, or null to go on. With a secret:
 *  verify (any host). With none: skip only on a local dev host (wrangler pages dev);
 *  anywhere else refuse with a 503, so a lost secret can never switch captcha off in
 *  production. (Web needs no skip: it always verifies, with a local secret in
 *  web/.dev.vars.) */
export async function captchaRefusal(env: Env, req: Request, token: unknown, reject: Rejecter): Promise<Response | null> {
  if (env.TURNSTILE_SECRET) {
    const ok = typeof token === 'string' && (await verifyTurnstile(token, env.TURNSTILE_SECRET));
    return ok ? null : reject(403, 'captcha', 'captcha failed');
  }
  if (LOCAL_HOSTS.has(new URL(req.url).hostname)) return null;
  if (!warnedNoTurnstile) {
    warnedNoTurnstile = true;
    console.error('TURNSTILE_SECRET is not set: collect refuses new maps and points until the secret is set.');
  }
  return reject(503, 'captcha', 'captcha is not configured on this server; please try again later', 'TURNSTILE_SECRET unset');
}

const CONTRIBUTOR_MAX = 120;

/** The contributor name sent with a record or import: trimmed, null when blank,
 *  undefined when too long (refused). */
export function contributorOf(v: unknown): string | null | undefined {
  const name = typeof v === 'string' ? v.trim() : '';
  if (!name) return null;
  return name.length <= CONTRIBUTOR_MAX ? name : undefined;
}
export const CONTRIBUTOR_TOO_LONG = `contributor name must be at most ${CONTRIBUTOR_MAX} characters`;
