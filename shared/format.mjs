// Escaping and number/date formatting, in one place for every surface: the
// prerender (node), the Pages Functions, the web app and collect. Plain ESM so
// all of them can import it (types in format.d.mts).

const HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

/** Escape text for HTML content or a quoted attribute. null/undefined -> ''. */
export function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => HTML_ESCAPES[c]);
}

const HTML_UNESCAPES = Object.fromEntries(Object.entries(HTML_ESCAPES).map(([c, e]) => [e, c]));

/** The reverse of escapeHtml: decodes its five entities, and no others. */
export function unescapeHtml(s) {
  return String(s ?? '').replace(/&(amp|lt|gt|quot|#39);/g, (e) => HTML_UNESCAPES[e]);
}

const LD_ESCAPES = { '<': '\\u003c', '>': '\\u003e', '&': '\\u0026' };

/** A JSON-LD <script> tag for `obj`. < > & become \u escapes, so no string in
 *  the data can close the tag or open a comment; JSON.parse reads it back unchanged. */
export function ldJsonScript(obj) {
  return `<script type="application/ld+json">${JSON.stringify(obj).replace(/[<>&]/g, (c) => LD_ESCAPES[c])}</script>`;
}

/** "512 B", "221 KB", "5.0 MB", "3.00 GB"; "n/a" when unknown. */
export function fmtBytes(n) {
  if (n == null) return 'n/a';
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(0) + ' KB';
  if (n < 1024 * 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + ' MB';
  return (n / 1024 / 1024 / 1024).toFixed(2) + ' GB';
}

/** A whole number in Indian grouping (29,40,912); "n/a" when unknown, like fmtBytes. */
export const fmtInt = (n) => (n == null ? 'n/a' : n.toLocaleString('en-IN'));

/** Compact count: one decimal while it reads (9.3k, 22.1k), whole units after (250k), then M. */
export function fmtCount(n) {
  const compact = (v, suffix) => (v < 100 ? v.toFixed(1).replace(/\.0$/, '') : String(Math.round(v))) + suffix;
  if (n < 1000) return String(n);
  if (n < 1_000_000) return compact(n / 1000, 'k');
  return compact(n / 1_000_000, 'M');
}

/** "1 point", "3 points": a count and its noun, plural unless the count is one.
 *  `many` is an irregular plural ("cities"). */
export const plural = (n, word, many = `${word}s`) => `${n} ${n === 1 ? word : many}`;

const DAY_MS = 86_400_000;

/** How long ago `then` was, in words: "today", "yesterday", "3 days ago",
 *  "1 month ago", "2 years ago". Takes ms, an ISO string or a Date. */
export function relativeTime(then, now = Date.now()) {
  const days = Math.floor(Math.max(0, +now - +new Date(then)) / DAY_MS);
  if (days < 1) return 'today';
  if (days === 1) return 'yesterday';
  if (days < 30) return `${days} days ago`;
  if (days < 365) return `${plural(Math.floor(days / 30), 'month')} ago`;
  return `${plural(Math.floor(days / 365), 'year')} ago`;
}

/** "26 May 2026" from an ISO date or timestamp (the date part, in UTC). */
export function fmtDate(iso) {
  return new Date(String(iso).slice(0, 10) + 'T00:00:00Z').toLocaleDateString('en-GB', {
    day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
  });
}
