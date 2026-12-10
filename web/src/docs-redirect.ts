// The request, support and grant form moved from /docs to /take-part (5 Dec 2026). Links to /docs#request,
// #support and #grants (old bookmarks, older MCP answers, posts) land on the same card there, with their
// ?q= or ?support= kept. A hash never reaches the server, so this runs in the page.
//
// It also patches the live download total into "N downloads so far." (live-counts.ts), as home and /layers do.
import { kindOfHash } from './take-part-hash';
import { refreshLiveCounts } from './live-counts';

/** Where a /docs link with this query and hash belongs on /take-part, or null when it stays on /docs. */
export function takePartUrl(search: string, hash: string): string | null {
  return kindOfHash(hash) ? `/take-part${search}${hash}` : null;
}

if (typeof location !== 'undefined') {
  const to = takePartUrl(location.search, location.hash);
  if (to) location.replace(to);
  else refreshLiveCounts();
}
