// What people search for (owner, 2026-12-11): the words typed into the site's
// search and sent as q to list_layers through the API and MCP, so the ops
// dashboard can show which searches find nothing and which tags to add next
// (scripts/search_tags.json).
//
// Privacy: one row per (UTC day, surface, term) with a count and the layers
// the latest of that day's searches found, as the server counted them (never a
// number the caller sends, which a forged request could set to 0). No IP, no time of day, nothing that tells
// searchers apart. A term that looks like an email, a phone number or a
// coordinate is not kept; others are cut to 80 characters. Rows are deleted 90
// days after their day by the hourly CI housekeeping (SEARCH_TERMS_RETENTION_SQL),
// as /privacy says. Each caller (a daily hash of the IP, never stored with the
// term) is held to SEARCHES_PER_DAY, so a script can't fill the table.
import { bumpWindow } from '../../../shared/rate-window';
import { searchMatches } from '../../../shared/search.mjs';
import { fetchBakedJson, type AssetCtx } from './catalog-loader';
import { logFailure } from './http';
import { ResolvedCache } from './isolate-cache';
import { ipHashFor, submitterSalt } from './submit-helpers';
import { isCountedRequest } from './usage';

export type SearchSurface = 'site' | 'api' | 'mcp';
type RunnableD1 = Pick<D1Database, 'prepare'>;

const MAX_TERM = 80;
const SEARCHES_PER_DAY = 300;
const EMAIL = /\S+@\S+\.\S+/;
// eight or more digits with any separators between them: a phone number, never a pincode or ward number
const LONG_NUMBER = /(?:\d[\s().+/-]*){8,}/;
// two decimal numbers side by side: "12.97, 77.59", a point someone is at
const COORDINATE = /\d+\.\d+\s*[,;\s]\s*-?\d+\.\d+/;

/** The term kept for a query, or null when nothing should be kept. */
export function searchTerm(query: string): string | null {
  const term = String(query ?? '').toLowerCase().replace(/\s+/g, ' ').trim();
  if (!term || EMAIL.test(term) || COORDINATE.test(term) || LONG_NUMBER.test(term.replace(/\./g, ''))) return null;
  return term.slice(0, MAX_TERM);
}

export const SEARCH_TERMS_RETENTION_SQL = "DELETE FROM search_terms WHERE day < date('now', '-90 days')";

type Ctx = { request: Request; env: { DB?: RunnableD1; IP_SALT?: string }; waitUntil(p: Promise<unknown>): void };

/** Count a search on the live site (not a preview, crawler or our smoke test),
 *  without delaying the answer (waitUntil; a failure is logged and nothing is
 *  kept). `results`: the layers found, or a function that counts them, called
 *  only once the caller is inside its allowance. */
export function recordSearch(
  ctx: Ctx, query: string, results: number | (() => Promise<number>), surface: SearchSurface, now = new Date(),
): void {
  const term = searchTerm(query);
  const db = ctx.env.DB;
  if (!term || !db || !isCountedRequest(ctx.request)) return;
  ctx.waitUntil((async () => {
    const caller = `search:${await ipHashFor(ctx.request, submitterSalt(ctx.env), () => now)}`;
    if (!(await bumpWindow(db, caller, 'day', SEARCHES_PER_DAY, now.getTime()))) return;
    const found = typeof results === 'number' ? results : await results();
    await db.prepare(
      `INSERT INTO search_terms (day, surface, term, searches, results)
       VALUES (?, ?, ?, 1, ?4)
       ON CONFLICT(day, surface, term)
       DO UPDATE SET searches = searches + 1, results = ?4`,
    ).bind(now.toISOString().slice(0, 10), surface, term, Math.max(0, Math.floor(found))).run();
  })().catch(logFailure('search count')));
}

/** A /layer-index.json row as the matcher reads it (web/src/catalog-filter.ts LayerIndexEntry). */
type IndexRow = { p: string; b: string; n?: number };
type IndexCards = { primary: string; body: string; layers: number }[];

// One load per isolate: the index changes only with a deploy.
const layerIndex = new ResolvedCache<IndexCards>();

/** The layers the site's search finds for `query`: the same matcher (shared/search.mjs) over the
 *  same /layer-index.json, counting layers as the page does (a row holds n, 1 when absent).
 *  Rejects when the deploy has no readable index, so no guessed count is kept. */
export async function siteSearchResults(ctx: AssetCtx, query: string): Promise<number> {
  const cards = await layerIndex.get('', async () => {
    const rows = await fetchBakedJson<IndexRow[]>(ctx, '/layer-index.json');
    if (!Array.isArray(rows)) throw new Error('layer-index.json missing or unreadable');
    return rows.map((r) => ({ primary: r.p, body: r.b, layers: r.n ?? 1 }));
  }, ctx.request);
  const matches = searchMatches(cards, query);
  return cards.reduce((n, c, i) => n + (matches[i] ? c.layers : 0), 0);
}

export function __resetLayerIndexForTest(): void {
  layerIndex.clear();
}
