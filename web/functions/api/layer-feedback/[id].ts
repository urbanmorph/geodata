// /api/layer-feedback/<layer>: "Useful" and "Report a problem" on every layer (lib/layer-feedback.ts).
//   GET                                       { useful, myVote, problems_open }
//   POST { kind: 'useful', vote: 1 | 0 }      records or takes back this person's vote; answers as GET
//   POST { kind: 'problem', what, lat?, lng?, email?, turnstile_token }
//                                             saves a problem report (layer_requests, kind 'problem'); 201
// channel 'mcp' in the body is the MCP tool layer_feedback: no Turnstile, a tighter limit of its own, no email,
// and the row says it came through the MCP. Cross-site writes are refused by the /api middleware.
import type { Env } from '../_middleware';
import { verifyTurnstile } from '../../lib/turnstile';
import { checkRateLimit } from '../../lib/ratelimit';
import { json } from '../../lib/http';
import { ipHashFor, ipHashStable, nanoid, submitterSalt } from '../../lib/submit-helpers';
import {
  feedbackAllowed, layerExists, layerFeedback, recordLayerVote, saveProblem, validateProblem, type Channel,
} from '../../lib/layer-feedback';

type Ctx = EventContext<Env, 'id', Record<string, unknown>>;

// The count is the same for everyone, but myVote is this person's: a browser may keep it, a shared cache never.
const PRIVATE = { 'cache-control': 'private, no-cache' };
const notFound = () => json(404, { error: 'no such layer' });
const tooMany = (retryAfter = 3600) =>
  json(429, { error: 'too many from here; try again later' }, { 'retry-after': String(retryAfter) });

export const onRequestGet = async (ctx: Ctx): Promise<Response> => {
  const id = String(ctx.params.id);
  if (!(await layerExists(ctx, id))) return notFound();
  const ipHash = await ipHashStable(ctx.request, submitterSalt(ctx.env));
  return json(200, await layerFeedback(ctx.env.DB, id, ipHash), PRIVATE);
};

export const onRequestPost = async (ctx: Ctx): Promise<Response> => {
  const id = String(ctx.params.id);
  let body: Record<string, unknown>;
  try {
    body = (await ctx.request.json()) as Record<string, unknown>;
  } catch {
    return json(400, { error: 'send JSON' });
  }
  if (!body || typeof body !== 'object') return json(400, { error: 'send JSON' });
  const channel: Channel = body.channel === 'mcp' ? 'mcp' : 'web';
  const { kind } = body;
  if (kind !== 'useful' && kind !== 'problem') return json(400, { error: "kind must be 'useful' or 'problem'" });
  if (kind === 'useful') {
    if (body.vote !== 1 && body.vote !== 0) return json(400, { error: 'vote must be 1 (useful) or 0 (take it back)' });
    if (!(await layerExists(ctx, id))) return notFound();
    const stable = await ipHashStable(ctx.request, submitterSalt(ctx.env));
    if (!(await feedbackAllowed(ctx.env.DB, channel === 'mcp' ? 'mcp' : 'vote', stable))) return tooMany();
    await recordLayerVote(ctx.env.DB, id, stable, body.vote, channel);
    return json(200, await layerFeedback(ctx.env.DB, id, stable), PRIVATE);
  }

  // A problem report. The MCP passes on no email.
  const problem = validateProblem(channel === 'mcp' ? { ...body, email: '' } : body);
  if (!problem.ok) return json(400, { error: problem.error, field: problem.field });
  if (channel === 'web' && !(await verifyTurnstile(body.turnstile_token as string, ctx.env.TURNSTILE_SECRET || ''))) {
    return json(403, { error: 'the verification check failed; reload the page and try again' });
  }
  if (!(await layerExists(ctx, id))) return notFound();
  const salt = submitterSalt(ctx.env);
  // The web form shares the allowance of the site's other forms (5 an hour, 20 a day); the MCP has its own.
  const daily = await ipHashFor(ctx.request, salt);
  if (channel === 'mcp') {
    if (!(await feedbackAllowed(ctx.env.DB, 'mcp', await ipHashStable(ctx.request, salt)))) return tooMany();
  } else {
    const rate = await checkRateLimit(ctx.env.DB, daily);
    if (!rate.ok) return tooMany(rate.retryAfter);
  }
  const reference = `req_${nanoid(10)}`;
  try {
    await saveProblem(ctx.env.DB, id, problem.value, channel, daily, reference);
  } catch (e) {
    console.error('layer-feedback insert failed', (e as Error).message);
    return json(500, { error: "we couldn't save your report, and nothing was kept; please try again" });
  }
  return json(201, { reference, message: "Thanks. We'll look at it. If you left an email, we'll tell you what we find." });
};
