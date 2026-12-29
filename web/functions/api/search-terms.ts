// POST /api/search-terms {q, answered?, opened?, again?}: the site's search box says what was searched
// (web/src/search-log.ts, once a search settles). The layers it found are counted
// here, with the site's own matcher over /layer-index.json: the n the page sends is
// ignored, so a forged request can't mark a term as finding nothing. Counted
// and capped by lib/search-terms.ts's rules, like the API's own searches; only from
// the site's own pages (Origin, which stops other sites' pages, not scripts). Always
// answers 204: the page never waits on it.
import { recordSearch, siteSearchResults } from '../lib/search-terms';
import { readJson, TooLarge } from '../../../shared/read-body';

type Env = { DB?: D1Database; IP_SALT?: string; ASSETS?: Fetcher };
const MAX_SEARCH_BYTES = 4_000; // a search is a few words
const done = () => new Response(null, { status: 204 });

export const onRequestPost: PagesFunction<Env> = async (ctx) => {
  if (ctx.request.headers.get('origin') !== new URL(ctx.request.url).origin) return done();
  const body = await readJson(ctx.request, MAX_SEARCH_BYTES);
  if (!body || body instanceof TooLarge || typeof body.q !== 'string') return done();
  const q = body.q;
  recordSearch(ctx, q, () => siteSearchResults(ctx, q), 'site', new Date(),
    { answered: body.answered === 1, opened: body.opened === 1, again: body.again === 1 });
  return done();
};
