// POST /api/search-terms {q, n}: the site's search box says what was searched and
// how many layers it found (web/src/search-log.ts, once a search settles). Counted
// and capped by lib/search-terms.ts's rules, like the API's own searches; only from
// the site's own pages (Origin, which stops other sites' pages, not scripts). Always
// answers 204: the page never waits on it.
import { recordSearch } from '../lib/search-terms';

type Env = { DB?: D1Database; IP_SALT?: string };
const done = () => new Response(null, { status: 204 });

export const onRequestPost: PagesFunction<Env> = async (ctx) => {
  if (ctx.request.headers.get('origin') !== new URL(ctx.request.url).origin) return done();
  let body: { q?: unknown; n?: unknown };
  try {
    body = JSON.parse((await ctx.request.text()).slice(0, 1000));
  } catch {
    return done();
  }
  if (typeof body?.q !== 'string') return done();
  recordSearch(ctx, body.q, Number.isInteger(body.n) && (body.n as number) >= 0 ? (body.n as number) : 0, 'site');
  return done();
};
