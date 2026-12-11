// Tells the site what was searched (POST /api/search-terms), once a search has
// settled: no keystroke for SETTLE_MS, or the page is left first. Each settled
// term is sent once per page, so "w", "wa", "war" while typing "ward" are never
// sent. The server keeps the term, a count and the layers found, per day; no
// identity (functions/lib/search-terms.ts, /privacy).

const SETTLE_MS = 1500;
let pending: { q: string; n: number } | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;
const sent = new Set<string>();

function flush(): void {
  clearTimeout(timer);
  const p = pending;
  pending = null;
  if (!p) return;
  const key = p.q.toLowerCase();
  if (sent.has(key)) return;
  sent.add(key);
  fetch('/api/search-terms', { method: 'POST', keepalive: true, body: JSON.stringify(p) }).catch(() => {});
}

/** Note the search in the box and how many layers it found; sent once it settles. */
export function noteSearch(query: string, found: number): void {
  const q = query.trim();
  clearTimeout(timer);
  pending = q.length >= 2 ? { q, n: found } : null;
  if (pending) timer = setTimeout(flush, SETTLE_MS);
}

if (typeof window !== 'undefined') window.addEventListener('pagehide', flush);
