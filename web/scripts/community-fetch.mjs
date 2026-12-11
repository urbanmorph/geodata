// What the build does when it can't read the accepted community submissions from D1
// (prerender.mjs fetchCommunitySubmissions). Reading the live database (COMMUNITY_FROM=remote,
// as CI does on main) a failure stops the build: an empty grid would deploy bharatlas.com with
// every community card missing. A local build carries on without them, and says so.

/** The wrangler D1 call's time limit, so a hung wrangler fails the job instead of hanging it. */
export const COMMUNITY_FETCH_TIMEOUT_MS = 120_000;

/** Throws for the live database; for a local one, warns and returns no rows. */
export function communityFetchFailed(scope, err, warn = console.warn) {
  const what = `[prerender] community fetch (${scope}) failed: ${err?.message || err}.`;
  if (scope === 'remote') throw new Error(`${what} Not building without the community grid.`);
  warn(`${what} Build continues with empty community grid.`);
  return [];
}
