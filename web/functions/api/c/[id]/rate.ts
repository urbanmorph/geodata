// /api/c/:id/rate: the "Useful" button on a community layer's page (public/c-vote.js).
//   GET  → { up, down, score, myVote } for this person (down is always 0: the down vote was retired)
//   POST { vote: 1 | 0 } → records or takes back the vote
// The votes are the layer's (layer_votes, layer id c_<id>, migration 0024), shared with the About panel of the
// layer's map; the answer keeps its old shape so a page already open keeps working.
import type { Env } from '../../_middleware';
import { acceptedSubmission } from '../../../lib/submissions';
import { castVote, COMMUNITY_PREFIX, feedbackFor } from '../../../lib/layer-feedback';
import { json as j } from '../../../lib/http';
import { CACHE_CONTROL } from '../../../lib/edge-cache';
import { MAX_FORM_BYTES, readJson, TooLarge } from '../../../../../shared/read-body';

type Params = { id: string };
type Ctx = Parameters<PagesFunction<Env, keyof Params>>[0];

const tally = (f: { useful: number; myVote: 0 | 1 }) => ({ up: f.useful, down: 0, score: f.useful, myVote: f.myVote });

/** The layer id (c_<id>) of an accepted submission, or null. */
async function layerOf(ctx: Ctx): Promise<string | null> {
  const id = ctx.params.id as string;
  return (await acceptedSubmission(ctx.env.DB, id)) ? COMMUNITY_PREFIX + id : null;
}

export const onRequestGet: PagesFunction<Env, keyof Params> = async (ctx) => {
  const layer = await layerOf(ctx);
  if (!layer) return j(404, { error: 'not found' });
  return j(200, tally(await feedbackFor(ctx, layer)), { 'cache-control': CACHE_CONTROL.personal });
};

export const onRequestPost: PagesFunction<Env, keyof Params> = async (ctx) => {
  const body = await readJson(ctx.request, MAX_FORM_BYTES);
  if (body instanceof TooLarge) return j(413, { error: body.error });
  if (!body) return j(400, { error: 'invalid JSON body' });
  const vote = body.vote;
  if (vote !== 1 && vote !== 0) return j(400, { error: 'vote must be 1 (useful) or 0 (clear)' });
  const layer = await layerOf(ctx);
  if (!layer) return j(404, { error: 'not found' });
  const feedback = await castVote(ctx, layer, vote, 'web');
  if (!feedback) return j(429, { error: 'too many votes from here; try again later' }, { 'retry-after': '3600' });
  return j(200, tally(feedback));
};
