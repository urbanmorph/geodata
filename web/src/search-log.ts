// Tells the site what was searched (POST /api/search-terms), once a search has
// settled: no keystroke for SETTLE_MS, or the page is left first. Each settled
// term is sent once per page, so "w", "wa", "war" while typing "ward" are never
// sent. With it go two yes-or-no facts: whether the box itself answered (a ward,
// a place, a point) and whether a result was opened. The server counts the layers
// found, per day; no identity (functions/lib/search-terms.ts, /privacy).

const SETTLE_MS = 1500;
type Note = { q: string; answered: boolean; opened: boolean };
let now: Note | null = null; // the search in the box
let timer: ReturnType<typeof setTimeout> | undefined;
const sent = new Map<string, Note>(); // what the server has been told of each term

const keyOf = (q: string) => q.trim().toLowerCase();

/** Send what is new about the search in the box: the search itself, then only a fact that came later. */
function flush(): void {
  clearTimeout(timer);
  if (!now) return;
  const key = keyOf(now.q);
  const before = sent.get(key);
  const answered = now.answered && !before?.answered;
  const opened = now.opened && !before?.opened;
  if (before && !answered && !opened) return;
  sent.set(key, { q: now.q, answered: now.answered || !!before?.answered, opened: now.opened || !!before?.opened });
  const body = JSON.stringify({ q: now.q, ...(before ? { again: 1 } : {}), ...(answered ? { answered: 1 } : {}), ...(opened ? { opened: 1 } : {}) });
  fetch('/api/search-terms', { method: 'POST', keepalive: true, body }).catch(() => {});
}

/** Note the search in the box; sent once it settles. */
export function noteSearch(query: string): void {
  const q = query.trim();
  if (now && keyOf(now.q) === keyOf(q)) return; // the same search again
  clearTimeout(timer);
  now = q.length >= 2 ? { q, answered: false, opened: false } : null;
  if (now) timer = setTimeout(flush, SETTLE_MS);
}

/** The box answered the search itself. Sent with the search, or after it when the answer came later. */
export function noteAnswer(query: string): void {
  if (!now) noteSearch(query);
  if (!now || keyOf(now.q) !== keyOf(query)) return;
  now.answered = true;
  if (sent.has(keyOf(query))) flush();
}

/** A result of the search was opened: said at once, as the page is about to go. */
export function noteOpened(query: string): void {
  if (!now || keyOf(now.q) !== keyOf(query)) return;
  now.opened = true;
  flush();
}

if (typeof window !== 'undefined') window.addEventListener('pagehide', flush);
