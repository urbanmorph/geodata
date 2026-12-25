// Site-wide use, shown on /layers (a small block under the title) and in the
// home line: downloads always; API and MCP queries once they pass
// API_SHOW_MIN. API/MCP counting started on 17 Nov 2026 (#277), so until the
// count means something it stays off the page rather than reading as "unused".
// Read from /api/v1/usage at build time; nothing new is stored.
import { escapeHtml as esc, fmtCount } from '../../shared/format.mjs';
import { SITE_ORIGIN as ORIGIN } from '../../shared/sitemap.mjs';

export const API_SHOW_MIN = 1000;
const API_SINCE = '17 Nov 2026';

/** { api, mcp } totals from the live API, or null (offline, error, timeout). */
export async function fetchUsageTotals(fetchImpl = fetch) {
  try {
    const res = await fetchImpl(`${ORIGIN}/api/v1/usage`, {
      headers: { 'user-agent': 'bharatlas-build/1.0' },
      signal: AbortSignal.timeout(8000),
    });
    if (!res.ok) return null;
    const { total } = await res.json();
    return { api: Number(total?.api) || 0, mcp: Number(total?.mcp) || 0 };
  } catch {
    return null;
  }
}

const queries = ({ api, mcp }) => api + mcp;
const showApi = (u) => queries(u) >= API_SHOW_MIN;

/** Appended to the home line after the download total: ' · 1.5k API queries', or ''. */
export function homeUsageSuffix(u) {
  return showApi(u) ? ` · <span class="search-meta__count">${fmtCount(queries(u))}</span> API queries` : '';
}
