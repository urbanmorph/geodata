// Ward names in the home search: "Husainabad" answers "Hussainabad is ward 59 in Lucknow" above the results,
// before anyone is offered "Request this layer" for a place we already map (owner, 2026-12-05). The index
// (/ward-names.json) is built by prerender from the ward-index sidecars, every ward map in ward-places order
// (a city's current map first), and fetched the first time a search needs it. A name only a city's other map
// has (Koramangala: BBMP 2022, not the GBA map) is answered from that map, named. Pure: main.ts owns the
// DOM and fetch. No imports but a shared .mjs: prerender (plain Node) loads this file too.
import { escapeHtml as esc } from '../../shared/format.mjs';

// The older names and the spelling-tolerant key live in shared/place-names.mjs, so prerender (plain Node) and
// town-names.ts read the same ones.
export { CITY_ALIASES, nameKey } from '../../shared/place-names.mjs';
import { CITY_ALIASES, nameCandidates, nameKey, placeTokens } from '../../shared/place-names.mjs';

/** layers: [id, city, ward count, the map's title when it is not the city's first map ('' when it is)];
 *  wards: [layer index, ward number, name]; places: [layer index, ward number, locality], the localities an
 *  official list gives a ward (Chandigarh's sectors, Guwahati's "areas included"), each once per ward. */
export type WardNames = {
  layers: [string, string, number, string][]; wards: [number, string, string][]; places?: [number, string, string][];
};
/** A ward found by its name, or (locality: true) by a locality in it; `name` is then the locality. */
export type WardHit = {
  layerId: string; city: string; no: string; name: string; total: number; other: string; locality?: true;
};
type Sidecar = { id: string; place: string; rows: { no: string; name?: string | null; localities?: string[] }[] };

const MIN_KEY = 4;
const MAX_HITS = 3;
const FILLER = new Set(['ward', 'wards', 'in', 'the', 'area', 'city', 'no', 'number']);

const words = (s: string) => s.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);

/** The index: every map with a sidecar, in order (a city's current map before its others), named wards
 *  only. cityOf names a layer's city (ward-places.ts: "Bengaluru" for both its maps; the sidecar's place
 *  otherwise); titleOf names a map, shown when an answer comes from a city's other map. */
export function buildWardNames(sidecars: Sidecar[], order: string[], cityOf: Record<string, string> = {},
  titleOf: Record<string, string> = {}): WardNames {
  const byId = new Map(sidecars.map((s) => [s.id, s]));
  const seen = new Set<string>();
  const cities = new Set<string>();
  const out: WardNames = { layers: [], wards: [], places: [] };
  for (const id of order) {
    const s = byId.get(id);
    const city = cityOf[id] || s?.place || '';
    if (!s || !city || seen.has(id)) continue;
    seen.add(id);
    const other = cities.has(city) ? titleOf[id] || id : '';
    cities.add(city);
    const i = out.layers.push([id, city, s.rows.length, other]) - 1;
    for (const r of s.rows) {
      const name = (r.name || '').trim();
      if (name) out.wards.push([i, String(r.no), name]);
      const keys = new Set([nameKey(name)]);
      for (const p of r.localities ?? []) {
        const k = nameKey(p);
        if (k && !keys.has(k)) out.places!.push([i, String(r.no), p]);
        keys.add(k);
      }
    }
  }
  return out;
}

/** The wards whose name the query names (from a word start), narrowed to a city the query names; the exact
 *  name first, then names that start with it, then the rest; a name both of a city's maps have, once, from
 *  its current map; at most three. A locality answers just after a ward name matched as closely (an exact
 *  locality before a ward name that only starts with the query), a ward once. The query is read as the names it
 *  can mean, in order (nameCandidates: an address's comma parts, the words that make a name), and answered by the
 *  first that finds any. A "ward 9 ahmedabad" query is the ward-number answer's (ward-answer.ts). */
export function findWards(index: WardNames, query: string): WardHit[] {
  let text = ` ${placeTokens(query).map((w) => CITY_ALIASES[w] || w).join(' ')} `;
  if (/ wards? /.test(text) && /\d/.test(text)) return [];
  const cities = new Set<string>();
  for (const [, city] of index.layers) {
    const c = ` ${words(city).join(' ')} `;
    if (text.includes(c)) {
      cities.add(city);
      text = text.replace(c, ' ');
    }
  }
  const names = nameCandidates(text.split(' ').filter(Boolean), FILLER, MIN_KEY, cities.size > 0);
  if (!names.length) return [];
  const whole = new Map<string, number>(); // a name that must be a whole ward name: its place in the order
  names.forEach((n, j) => { if (!n.loose) whole.set(n.key, j); });
  // [name, rank, entry]: the name (its place in the order) it matched; ward names first, then localities (rank
  // + 0.5); an entry is its index in that order
  const entries = [...index.wards, ...(index.places ?? [])];
  const ranked: [number, number, number][] = [];
  entries.forEach(([li, , name], i) => {
    if (cities.size && !cities.has(index.layers[li][1])) return;
    const ws = words(name);
    const full = nameKey(name);
    let best: [number, number] | null = whole.has(full) ? [whole.get(full)!, 0] : null;
    for (let j = 0; j < names.length && (!best || j < best[0]); j++) {
      const q = names[j].key;
      if (!names[j].loose) continue;
      const rank = full === q ? 0 : full.startsWith(q) ? 1
        : ws.some((_, k) => k > 0 && nameKey(ws.slice(k).join(' ')).startsWith(q)) ? 2 : -1;
      if (rank >= 0) best = [j, rank];
    }
    if (best) ranked.push([best[0], best[1] + (i < index.wards.length ? 0 : 0.5), i]);
  });
  const first = Math.min(...ranked.map((r) => r[0])); // the first name that finds any answers
  const once = new Set<string>();
  const hits: WardHit[] = [];
  for (const [, , i] of ranked.filter((r) => r[0] === first).sort((a, b) => a[1] - b[1] || a[2] - b[2])) {
    const [li, no, name] = entries[i];
    const [layerId, city, total, other] = index.layers[li];
    const locality = i >= index.wards.length;
    // a ward name once per city (from its current map); a ward found by its localities once
    const key = locality ? `${layerId}|${no}` : `${city}|${nameKey(name)}`;
    if (once.has(key)) continue;
    once.add(key);
    hits.push(locality ? { layerId, city, no, name, total, other, locality } : { layerId, city, no, name, total, other });
    if (hits.length === MAX_HITS) break;
  }
  return hits;
}

/** The answer card above the search results: one ward, or a short list of them; '' for none. */
export function wardNamesHtml(hits: WardHit[]): string {
  if (!hits.length) return '';
  if (hits.length === 1) {
    const [h] = hits;
    const title = h.locality
      ? `${esc(h.name)} is in <strong>ward ${esc(h.no)}</strong>, ${esc(h.city)}`
      : `${esc(h.name)} is <strong>ward ${esc(h.no)}</strong> in ${esc(h.city)}`;
    return `<p class="ward-answer__title">${title}</p>` +
      `<p class="ward-answer__meta">${h.other ? `On ${esc(h.other)}, ` : ''}1 of ${h.total} wards in ${esc(h.city)}</p>` +
      `<a class="btn btn--fill ward-answer__go" href="/view/${encodeURIComponent(h.layerId)}">View map</a>`;
  }
  return `<p class="ward-answer__title">Wards matching your search</p>` +
    `<ul class="ward-answer__list">${hits.map(wardItemHtml).join('')}</ul>`;
}

/** One ward in a list of answers. */
export function wardItemHtml(h: WardHit): string {
  const where = h.other ? `${esc(h.city)}, on ${esc(h.other)}` : esc(h.city);
  return `<li><a href="/view/${encodeURIComponent(h.layerId)}">${esc(h.name)}</a> <span class="ward-answer__meta">ward ${esc(h.no)}, ${where}</span></li>`;
}
