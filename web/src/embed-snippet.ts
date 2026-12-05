export function embedIframeHtml(layerId: string, origin: string): string {
  const src = `${origin}/embed/${encodeURIComponent(layerId)}`;
  return `<iframe src="${src}" width="100%" height="520" loading="lazy" frameborder="0" style="border:1px solid #e5e5e5;border-radius:8px;" allowfullscreen></iframe>`;
}

export function isEmbedPath(pathname: string): { embed: true; layerId: string } | { embed: false } {
  const m = pathname.match(/^\/embed\/([^/?#]+)\/?$/);
  if (!m) return { embed: false };
  return { embed: true, layerId: decodeURIComponent(m[1]) };
}

export function isViewPath(pathname: string): { view: true; layerId: string } | { view: false } {
  const m = pathname.match(/^\/view\/([^/?#]+)\/?$/);
  if (!m) return { view: false };
  return { view: true, layerId: decodeURIComponent(m[1]) };
}

/** The home page shows on load; /view and /embed open the map over it instead. */
export function catalogVisibleOnLoad(pathname: string): boolean {
  return !isViewPath(pathname).view && !isEmbedPath(pathname).embed;
}

/** Whether closing the map should go back (history.back) rather than home: this
 *  tab came here from another bharatlas page, so back returns the reader to
 *  their place on it (a /layers scroll, the home search). A shared link, another
 *  site, a new tab (nothing to go back to) or a reload of this same map go home. */
export function closeGoesBack(referrer: string, origin: string, href: string, historyLength: number): boolean {
  if (!referrer || historyLength < 2) return false;
  let from: URL;
  let here: URL;
  try {
    from = new URL(referrer);
    here = new URL(href);
  } catch {
    return false;
  }
  return from.origin === origin && from.pathname + from.search !== here.pathname + here.search;
}

// What the browser tab title should become after the user closes the map
// overlay. Paired with urlAfterCloseMap — when the URL flips back to /, the
// tab title also has to flip back from the per-layer "lgd states · bharatlas"
// (injected by the /view/<id> edge function via HTMLRewriter) to the home
// title. Returns the new title to apply, or null if no change is needed.
export function titleAfterCloseMap(pathname: string, hash: string, homeTitle: string): string | null {
  if (hash.startsWith('#view/')) return homeTitle;
  if (isViewPath(pathname).view) return homeTitle;
  return null;
}

// Combined URL + title decision for closing the map overlay. The caller
// MUST compute this from a pre-mutation snapshot of location.* and then
// apply both fields, never re-read location between the two applications.
// Earlier code called urlAfterCloseMap + replaceState first, then
// titleAfterCloseMap, which read the post-mutation '/' pathname and
// returned null — title silently stuck on the per-layer string injected
// by the /view/<id> edge function. One snapshot, one decision, both
// applications: the ordering bug becomes impossible.
export function nextStateOnClose(
  pathname: string,
  hash: string,
  search: string,
  homeTitle: string,
): { url: string; title: string | null } {
  return {
    url: urlAfterCloseMap(pathname, hash, search),
    title: titleAfterCloseMap(pathname, hash, homeTitle),
  };
}

// What the URL should become after the user closes the map overlay. Three
// call-sites (close button, Escape key, hash-clear) all funnel through here
// so the URL bar always matches what the user is looking at (the catalog).
// Without this, /view/<id> stays in the URL after close even though the
// page visually returns to the catalog list.
export function urlAfterCloseMap(pathname: string, hash: string, search: string): string {
  if (hash.startsWith('#view/')) {
    // Hash-based: the user was on / (or another page) and the map opened
    // via the hash. Drop the hash; keep the original pathname + query.
    return pathname + search;
  }
  if (isViewPath(pathname).view) {
    // Path-based: the user landed at /view/<id> via shared link or anchor
    // navigation from the catalog. Closing the map should return them to
    // the catalog home; preserve any query string.
    return '/' + search;
  }
  // Defensive no-op for non-view URLs (shouldn't happen, but safe).
  return pathname + hash + search;
}
