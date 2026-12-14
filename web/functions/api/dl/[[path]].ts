// GET /api/dl/<r2-key…>  — bumps a D1 counter then 302-redirects to R2.
// The counter increment is fire-and-forget via waitUntil so the redirect
// is never blocked on D1.

import type { Env } from '../_middleware';
import { classifyDownload, R2_PUBLIC_BASE as R2_BASE } from '../../lib/r2-keys';
import { loadCatalog } from '../../lib/catalog-loader';
import { DL_COUNT_PER_MINUTE, incrementDownload } from '../../lib/counters';
import { apiError, logFailure } from '../../lib/http';
import { isCountedRequest } from '../../lib/usage';
import { apiRateKey, takeToken } from '../../lib/api-ratelimit';
import { bumpWindow } from '../../../../shared/rate-window';

type Params = { path: string[] };

export const onRequestGet: PagesFunction<Env, keyof Params> = async (ctx) => {
  const segs = (ctx.params.path as string[]) || [];
  const key = segs.join('/');
  if (!key) return apiError(400, 'missing key');
  const location = `${R2_BASE}/${key}`;
  // Crawlers, link checkers, previews and local dev follow download links too: not downloads.
  if (!isCountedRequest(ctx.request)) return Response.redirect(location, 302);
  // Classify after answering: the redirect never waits on the catalog or D1.
  // One address counts at most DL_COUNT_PER_MINUTE downloads a minute; past
  // that it still downloads, uncounted. This isolate's token bucket drops a
  // burst without a D1 call; the minute window in D1 (rate_limits, key
  // dl:<ip hash>, one atomic upsert) holds the cap across isolates and colos.
  ctx.waitUntil(
    Promise.all([loadCatalog(ctx), apiRateKey(ctx.request, ctx.env.IP_SALT)])
      .then(async ([catalog, ip]) => {
        const cls = classifyDownload(key, catalog);
        if (!cls || !takeToken(`dl:${ip}`, DL_COUNT_PER_MINUTE).ok) return;
        if (!(await bumpWindow(ctx.env.DB, `dl:${ip}`, 'minute', DL_COUNT_PER_MINUTE))) return;
        await incrementDownload(ctx.env.DB, cls.layer_id, cls.state_code, cls.format);
      })
      .catch(logFailure('download count')),
  );
  return Response.redirect(location, 302);
};
