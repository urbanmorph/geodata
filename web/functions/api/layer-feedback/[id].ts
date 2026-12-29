// /api/layer-feedback/<layer>: "Useful" and "Report a problem" on every layer (lib/layer-feedback.ts).
//   GET                                       { useful, myVote, problems_open }
//   POST { kind: 'useful', vote: 1 | 0 }      records or takes back this person's vote; answers as GET
//   POST { kind: 'problem', what, lat?, lng?, email?, turnstile_token }
//                                             saves a problem report (layer_requests, kind 'problem'); 201
// channel 'mcp' in the body is the MCP tool layer_feedback: no Turnstile, a tighter limit of its own, no email,
// and the row says it came through the MCP. Cross-site writes are refused by the /api middleware.
import type { Env } from '../_middleware';
import { verifyTurnstile } from '../../lib/turnstile';
import { checkRateLimit, refundRateLimit } from '../../lib/ratelimit';
import { json, logFailure, logOutcome } from '../../lib/http';
import { ipHashFor, ipHashStable, nanoid, submitterSalt } from '../../lib/submit-helpers';
import {
  castVote, feedbackAllowed, feedbackFor, layerExists, saveProblem, validateProblem, type Channel,
} from '../../lib/layer-feedback';
import { CACHE_CONTROL } from '../../lib/edge-cache';
import { MAX_FORM_BYTES, readJson, TooLarge } from '../../../../shared/read-body';

type Ctx = EventContext<Env, 'id', Record<string, unknown>>;

// The count is the same for everyone, but myVote is this person's: a browser may keep it, a shared cache never.
const PRIVATE = { 'cache-control': CACHE_CONTROL.personal };
const notFound = () => json(404, { error: 'no such layer' });
const tooMany = (retryAfter = 3600) =>
  json(429, { error: 'too many from here; try again later' }, { 'retry-after': String(retryAfter) });

export const onRequestGet = async (ctx: Ctx): Promise<Response> => {
  const id = String(ctx.params.id);
  if (!(await layerExists(ctx, id))) return notFound();
  return json(200, await feedbackFor(ctx, id), PRIVATE);
};

export const onRequestPost = async (ctx: Ctx): Promise<Response> => {
  const id = String(ctx.params.id);
  const read = await readJson(ctx.request, MAX_FORM_BYTES);
  const body = read instanceof TooLarge ? null : read;
  const channel: Channel = body?.channel === 'mcp' ? 'mcp' : 'web';
  const kind = body?.kind;
  // One line per outcome: codes and field names only, never the report's text or email.
  const base: Record<string, string> = kind === 'useful' || kind === 'problem' ? { kind, channel } : { channel };
  const note = (fields: Parameters<typeof logOutcome>[1]) => logOutcome('layer_feedback', { ...base, ...fields });
  const refuse = (status: number, reason: string, res: Response, field?: string) => {
    note({ outcome: 'rejected', status, reason, ...(field ? { field } : {}) });
    return res;
  };
  if (read instanceof TooLarge) return refuse(413, 'too_large', json(413, { error: read.error }));
  if (!body) return refuse(400, 'not_json', json(400, { error: 'send JSON' }));
  if (kind !== 'useful' && kind !== 'problem') {
    return refuse(400, 'kind', json(400, { error: "kind must be 'useful' or 'problem'" }));
  }
  if (kind === 'useful') {
    if (body.vote !== 1 && body.vote !== 0) {
      return refuse(400, 'invalid', json(400, { error: 'vote must be 1 (useful) or 0 (take it back)' }), 'vote');
    }
    if (!(await layerExists(ctx, id))) return refuse(404, 'no_layer', notFound());
    const feedback = await castVote(ctx, id, body.vote, channel);
    if (!feedback) return refuse(429, 'rate_limit', tooMany());
    note({ outcome: 'saved', status: 200 });
    return json(200, feedback, PRIVATE);
  }

  // A problem report. The MCP passes on no email.
  const problem = validateProblem(channel === 'mcp' ? { ...body, email: '' } : body);
  if (!problem.ok) return refuse(400, 'invalid', json(400, { error: problem.error, field: problem.field }), problem.field);
  if (channel === 'web' && !(await verifyTurnstile(body.turnstile_token as string, ctx.env.TURNSTILE_SECRET || ''))) {
    return refuse(403, 'turnstile', json(403, { error: 'the verification check failed; reload the page and try again' }));
  }
  if (!(await layerExists(ctx, id))) return refuse(404, 'no_layer', notFound());
  const salt = submitterSalt(ctx.env);
  // The web form shares the allowance of the site's other forms (5 an hour, 20 a day); the MCP has its own.
  const daily = await ipHashFor(ctx.request, salt);
  if (channel === 'mcp') {
    if (!(await feedbackAllowed(ctx.env.DB, 'mcp', await ipHashStable(ctx.request, salt)))) return refuse(429, 'rate_limit', tooMany());
  } else {
    const rate = await checkRateLimit(ctx.env.DB, daily);
    if (!rate.ok) return refuse(429, 'rate_limit', tooMany(rate.retryAfter));
  }
  const reference = `req_${nanoid(10)}`;
  try {
    await saveProblem(ctx.env.DB, id, problem.value, channel, daily, reference);
  } catch (e) {
    note({ outcome: 'failed', status: 500, reason: 'insert', detail: (e as Error).message });
    // Nothing was kept, so a web report does not count against the hour.
    if (channel === 'web') await refundRateLimit(ctx.env.DB, daily).catch(logFailure('layer-feedback rate refund'));
    return json(500, { error: "we couldn't save your report, and nothing was kept; please try again" });
  }
  note({ outcome: 'saved', status: 201 });
  return json(201, { reference, message: "Thanks. We'll look at it. If you left an email, we'll tell you what we find." });
};
