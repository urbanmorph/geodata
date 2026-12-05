// Edge-rendered view page for /c/[id]. Pulls submission row + ratings count
// in parallel, renders pure HTML with full SEO head and JSON-LD Dataset.
// Kept in the colo for a minute (the vote count may lag that much); client-side
// JS handles the rating POST.

import { getSubmissionForView } from '../lib/submissions';
import { SUBMISSION_ID } from '../lib/submissions-sql';
import { COMMUNITY_PREFIX, layerFeedback } from '../lib/layer-feedback';
import { renderViewPage } from '../lib/render-view';
import { SECURITY_HEADERS_HTML } from '../lib/security-headers';
import type { Env as MiddlewareEnv } from '../api/_middleware';
import { notFoundResponse } from '../lib/not-found';
import { CACHE_CONTROL, cachedLive } from '../lib/edge-cache';

type Env = MiddlewareEnv;
type Params = { id: string };

const NOT_FOUND = {
  title: 'Submission not found',
  message: "This submission doesn't exist, was withdrawn, or hasn't been accepted yet.",
};

export const onRequestGet: PagesFunction<Env, keyof Params> = async (ctx) => {
  const id = ctx.params.id as string;

  if (!SUBMISSION_ID.test(id)) return notFoundResponse(ctx, NOT_FOUND);
  return cachedLive(ctx, () => render(ctx, id));
};

async function render(ctx: Parameters<PagesFunction<Env, keyof Params>>[0], id: string): Promise<Response> {
  const [submission, tally] = await Promise.all([
    getSubmissionForView(ctx.env.DB, id),
    layerFeedback(ctx.env.DB, COMMUNITY_PREFIX + id, ''),
  ]);
  // "N useful": the layer's votes (layer_votes, shared with its map's About panel).
  const ratingsCount = tally.useful;

  if (!submission) {
    return notFoundResponse(ctx, NOT_FOUND, { 'cache-control': 'public, max-age=60' });
  }

  const url = new URL(ctx.request.url);
  const html = renderViewPage({
    submission,
    ratingsCount,
    embed: url.searchParams.has('embed'),
  });

  return new Response(html, {
    headers: {
      'content-type': 'text/html; charset=utf-8',
      'cache-control': CACHE_CONTROL.page,
      ...SECURITY_HEADERS_HTML,
    },
  });
}

// HEAD (link checkers, crawlers) is answered like GET; other methods are not allowed.
export const onRequestHead = onRequestGet;

export const onRequest: PagesFunction<Env, keyof Params> = async () =>
  new Response('method not allowed', { status: 405 });
