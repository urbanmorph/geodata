// Where someone came from, when it is a page of ours whose results we follow (owner, 2026-12-30). A link there carries
// ?from=<page>; the form it leads to sends that on as came_from, kept with a map request, an upload or a new collect
// map (migration 0032). It names our page, never the person, and anything we don't know is dropped, not refused.
const PAGES = ['challenge'] as const;
export type CameFrom = (typeof PAGES)[number];

/** `v` when it is a page we know, else null. */
export const cameFrom = (v: unknown): CameFrom | null => PAGES.find((p) => p === v) ?? null;

/** The same, from an address's search part (location.search). */
export const cameFromSearch = (search: string): CameFrom | null => cameFrom(new URLSearchParams(search).get('from'));

/** `path`, carrying on the page this address came from, if any. */
export function withCameFrom(path: string, search: string): string {
  const from = cameFromSearch(search);
  return from ? `${path}?from=${from}` : path;
}
