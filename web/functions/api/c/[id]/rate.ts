// /api/c/:id/rate: the "Useful" button on a community layer's page (public/c-vote.js).
//   GET  → { up, down, score, myVote } for this person (down is always 0: the down vote was retired)
//   POST { vote: 1 | 0 } → records or takes back the vote
// The votes are the layer's (layer_votes, layer id c_<id>, migration 0024), shared with the About panel of the
// layer's map; the answer keeps its old shape so a page already open keeps working.
import type { Env } from '../../_middleware';
import { acceptedSubmission } from '../../../lib/submissions';
import { COMMUNITY_PREFIX, feedbackAllowed, layerFeedback, recordLayerVote } from '../../../lib/layer-feedback';
import { ipHashStable, submitterSalt } from '../../../lib/submit-helpers';
import { json as j } from '../../../lib/http';

type Params = { id: string };
type Ctx = Parameters<PagesFunction<Env, keyof Params>>[0];

const tally = (f: { useful: number; myVote: 0 | 1 }) => ({ up: f.useful, down: 0, score: f.useful, myVote: f.myVote });

async function voter(ctx: Ctx) {
  const id = ctx.params.id as string;
  if (!(await acceptedSubmission(ctx.env.DB, id))) return null;
  return { layer: COMMUNITY_PREFIX + id, ipHash: await ipHashStable(ctx.request, submitterSalt(ctx.env)) };
}

export const onRequestGet: PagesFunction<Env, keyof Params> = async (ctx) => {
  const v = await voter(ctx);
  if (!v) return j(404, { error: 'not found' });
  return j(200, tally(await layerFeedback(ctx.env.DB, v.layer, v.ipHash)), { 'cache-control': 'private, no-cache' });
};

export const onRequestPost: PagesFunction<Env, keyof Params> = async (ctx) => {
  let body: { vote?: unknown };
  try {
    body = (await ctx.request.json()) as { vote?: unknown };
  } catch {
    return j(400, { error: 'invalid JSON body' });
  }
  const vote = body?.vote;
  if (vote !== 1 && vote !== 0) return j(400, { error: 'vote must be 1 (useful) or 0 (clear)' });
  const v = await voter(ctx);
  if (!v) return j(404, { error: 'not found' });
  if (!(await feedbackAllowed(ctx.env.DB, 'vote', v.ipHash))) {
    return j(429, { error: 'too many votes from here; try again later' }, { 'retry-after': '3600' });
  }
  await recordLayerVote(ctx.env.DB, v.layer, v.ipHash, vote, 'web');
  return j(200, tally(await layerFeedback(ctx.env.DB, v.layer, v.ipHash)));
};
