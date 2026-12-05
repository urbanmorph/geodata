// Ward names in the home search: "Husainabad" answers "Hussainabad is ward 59 in Lucknow" above the results,
// before anyone is offered "Request this layer" for a place we already map (owner, 2026-12-05). The index
// (/ward-names.json) is built by prerender from the ward-index sidecars, every ward map in ward-places order
// (a city's current map first), and fetched the first time a search needs it. A name only a city's other map
// has (Koramangala: BBMP 2022, not the GBA map) is answered from that map, named. Pure: main.ts owns the
// DOM and fetch. No imports but a shared .mjs: prerender (plain Node) loads this file too.
import { escapeHtml as esc } from '../../shared/format.mjs';

/** Older and common city spellings people still search with (ward-answer.ts uses them too). */
export const CITY_ALIASES: Record<string, string> = {
  bangalore: 'bengaluru', bombay: 'mumbai', gurgaon: 'gurugram', calcutta: 'kolkata',
  madras: 'chennai', baroda: 'vadodara', vizag: 'visakhapatnam', cochin: 'kochi', mysore: 'mysuru',
  bhubaneshwar: 'bhubaneswar',
};

/** layers: [id, city, ward count, the map's title when it is not the city's first map ('' when it is)];
 *  wards: [layer index, ward number, name]. */
export type WardNames = { layers: [string, string, number, string][]; wards: [number, string, string][] };
export type WardHit = { layerId: string; city: string; no: string; name: string; total: number; other: string };
type Sidecar = { id: string; place: string; rows: { no: string; name?: string | null }[] };

const MIN_KEY = 4;
const MAX_HITS = 3;
const FILLER = new Set(['ward', 'wards', 'in', 'the', 'area', 'city', 'no', 'number']);

const words = (s: string) => s.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);

/** A spelling-tolerant key: letters and digits only, ee as i, oo as u, doubled letters once. */
export function nameKey(s: string): string {
  return words(s).join('').replace(/ee/g, 'i').replace(/oo/g, 'u').replace(/(.)\1+/g, '$1');
}

/** The index: every map with a sidecar, in order (a city's current map before its others), named wards
 *  only. cityOf names a layer's city (ward-places.ts: "Bengaluru" for both its maps; the sidecar's place
 *  otherwise); titleOf names a map, shown when an answer comes from a city's other map. */
export function buildWardNames(sidecars: Sidecar[], order: string[], cityOf: Record<string, string> = {},
  titleOf: Record<string, string> = {}): WardNames {
  const byId = new Map(sidecars.map((s) => [s.id, s]));
  const seen = new Set<string>();
  const cities = new Set<string>();
  const out: WardNames = { layers: [], wards: [] };
  for (const id of order) {
    const s = byId.get(id);
    const city = cityOf[id] || s?.place || '';
    if (!s || !city || seen.has(id)) continue;
    seen.add(id);
    const other = cities.has(city) ? titleOf[id] || id : '';
    cities.add(city);
    const i = out.layers.push([id, city, s.rows.length, other]) - 1;
    for (const r of s.rows) if ((r.name || '').trim()) out.wards.push([i, String(r.no), r.name!.trim()]);
  }
  return out;
}

/** The wards whose name the query names (from a word start), narrowed to a city the query names; the exact
 *  name first, then names that start with it, then the rest; a name both of a city's maps have, once, from
 *  its current map; at most three. A "ward 9 ahmedabad" query is the ward-number answer's (ward-answer.ts). */
export function findWards(index: WardNames, query: string): WardHit[] {
  let text = ` ${words(query).map((w) => CITY_ALIASES[w] || w).join(' ')} `;
  if (/ wards? /.test(text) && /\d/.test(text)) return [];
  const cities = new Set<string>();
  for (const [, city] of index.layers) {
    const c = ` ${words(city).join(' ')} `;
    if (text.includes(c)) {
      cities.add(city);
      text = text.replace(c, ' ');
    }
  }
  const q = nameKey(words(text).filter((w) => !FILLER.has(w)).join(' '));
  if (q.length < MIN_KEY) return [];
  const ranked: [number, number][] = [];   // [rank, ward index]
  index.wards.forEach(([li, , name], wi) => {
    if (cities.size && !cities.has(index.layers[li][1])) return;
    const ws = words(name);
    const full = nameKey(name);
    const rank = full === q ? 0 : full.startsWith(q) ? 1
      : ws.some((_, k) => k > 0 && nameKey(ws.slice(k).join(' ')).startsWith(q)) ? 2 : -1;
    if (rank >= 0) ranked.push([rank, wi]);
  });
  const once = new Set<string>();
  const hits: WardHit[] = [];
  for (const [, wi] of ranked.sort((a, b) => a[0] - b[0] || a[1] - b[1])) {
    const [li, no, name] = index.wards[wi];
    const [layerId, city, total, other] = index.layers[li];
    const key = `${city}|${nameKey(name)}`;
    if (once.has(key)) continue;
    once.add(key);
    hits.push({ layerId, city, no, name, total, other });
    if (hits.length === MAX_HITS) break;
  }
  return hits;
}

/** The answer card above the search results: one ward, or a short list of them; '' for none. */
export function wardNamesHtml(hits: WardHit[]): string {
  if (!hits.length) return '';
  const href = (h: WardHit) => `/view/${encodeURIComponent(h.layerId)}`;
  const where = (h: WardHit) => (h.other ? `${esc(h.city)}, on ${esc(h.other)}` : esc(h.city));
  if (hits.length === 1) {
    const [h] = hits;
    return `<p class="ward-answer__title">${esc(h.name)} is <strong>ward ${esc(h.no)}</strong> in ${esc(h.city)}</p>` +
      `<p class="ward-answer__meta">${h.other ? `On ${esc(h.other)}, ` : ''}1 of ${h.total} wards in ${esc(h.city)}</p>` +
      `<a class="btn btn--fill ward-answer__go" href="${href(h)}">View map</a>`;
  }
  return `<p class="ward-answer__title">Wards matching your search</p>` +
    `<ul class="ward-answer__list">${hits.map((h) =>
      `<li><a href="${href(h)}">${esc(h.name)}</a> <span class="ward-answer__meta">ward ${esc(h.no)}, ${where(h)}</span></li>`).join('')}</ul>`;
}
