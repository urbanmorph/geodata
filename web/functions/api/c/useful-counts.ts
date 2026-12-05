// GET /api/c/useful-counts — bulk useful tally for every community
// submission (layer_votes, layer id c_<id>). Client patches the prerendered 👍 counts on the home grid
// in-place so they're always current (no catalog.json drift), mirroring
// the /api/dl/counts pattern.
//
// Response shape: { "<submission_id>": <up_count>, ... }
// Submissions with zero up votes are omitted — the client treats missing
// entries as 0 (the baked default). A D1 failure is a 503.

import type { Env } from '../_middleware';
import { COMMUNITY_PREFIX, usefulCounts } from '../../lib/layer-feedback';
import { json } from '../../lib/http';
import { CACHE_CONTROL, cachedLive } from '../../lib/edge-cache';

export const onRequestGet: PagesFunction<Env> = (ctx) =>
  cachedLive(ctx, async () =>
    json(200, Object.fromEntries([...await usefulCounts(ctx.env.DB, COMMUNITY_PREFIX)]
      .map(([layer, n]) => [layer.slice(COMMUNITY_PREFIX.length), n])), { 'cache-control': CACHE_CONTROL.live }));
