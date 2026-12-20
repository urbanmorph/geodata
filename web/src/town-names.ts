// Towns in the home search: "Panaji" answers "Panaji, Goa: 31 wards" above the results, with a link that opens
// the all-India ward map (sbm_wards) framed on the town (/view/sbm_wards?bbox=...). A town with its own city ward
// map (Lucknow) links that map instead, since the layer's own notes say to prefer it. The towns come from
// shared/town_index.json (scripts/build_town_index.py); prerender resolves the city maps and writes
// /town-index.json, fetched the first time a search needs it. Pure: main.ts owns the DOM and fetch. No imports
// but shared code: prerender (plain Node) loads this file too.
import { escapeHtml as esc } from '../../shared/format.mjs';
import { CITY_ALIASES, nameKey } from '../../shared/place-names.mjs';

type Bbox = [number, number, number, number];
/** shared/town_index.json: [name, state, wards, w, s, e, n, other spellings?] per town. */
export type RawTownIndex = { layer: string; towns: ([string, string, number, number, number, number, number] |
  [string, string, number, number, number, number, number, string[]])[] };
/** /town-index.json: [name, state, wards, w, s, e, n, other spellings, city ward map id or ''] per town, and each
 *  city ward map's ward count. */
export type TownRow = [string, string, number, number, number, number, number, string[], string];
export type TownIndex = { layer: string; towns: TownRow[]; cities: Record<string, [number, string]> };
/** city: the city ward map's id ('' for none), cityName: its city (Mysuru for the town Mysore). */
export type TownHit = {
  name: string; state: string; wards: number; bbox: Bbox; layer: string; city: string; cityName: string; exact: boolean;
};

const MIN_KEY = 4;
const MAX_HITS = 3;
const FILLER = new Set(['ward', 'wards', 'map', 'maps', 'of', 'in', 'the', 'town', 'city', 'municipal', 'municipality',
  'corporation', 'council', 'list', 'boundary', 'boundaries']);

const words = (s: string) => s.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
/** A name's key with older names read as the current one (Mysore and Mysuru, Panjim and Panaji are one key). */
const canon = (ws: string[]) => nameKey(ws.map((w) => CITY_ALIASES[w] || w).join(' '));

/** The index the page reads: each town with the city ward map that covers it (the city's name in the town's, its
 *  state the same, the town's centre inside the map), the city's current map first (ward-places order). */
export function buildTownIndex(raw: RawTownIndex, places: Record<string, { city: string; stateName: string }>,
  bboxes: Record<string, Bbox>, rowsOf: Record<string, number>): TownIndex {
  const cities: Record<string, [number, string]> = {};
  const towns = raw.towns.map((t): TownRow => {
    const [name, state, wards, w, s, e, n] = t;
    const aka = (t[7] as string[] | undefined) ?? [];
    const cx = (w + e) / 2;
    const cy = (s + n) / 2;
    const key = canon(words(name));
    const city = Object.entries(places).find(([id, p]) => {
      const b = bboxes[id];
      return b && p.stateName === state && key.includes(canon(words(p.city)))
        && cx >= b[0] && cx <= b[2] && cy >= b[1] && cy <= b[3];
    })?.[0] ?? '';
    if (city) cities[city] = [rowsOf[city] ?? 0, places[city].city];
    return [name, state, wards, w, s, e, n, aka, city];
  });
  return { layer: raw.layer, towns, cities };
}

// Each town's keys and the states, worked out once per index (a search runs on every keystroke): per name and
// other spelling, the whole name's key and the keys of its later words onwards ("Bengaluru" of "Bruhat Bengaluru").
type Keys = { states: [string, string][]; towns: { full: string[]; tails: string[] }[] };
const KEYS = new WeakMap<TownIndex, Keys>();
function keysOf(index: TownIndex): Keys {
  let k = KEYS.get(index);
  if (!k) {
    const states = [...new Set(index.towns.map((t) => t[1]).filter(Boolean))].map((st): [string, string] => [st, ` ${words(st).join(' ')} `]);
    const towns = index.towns.map((t) => {
      const names = [t[0], ...t[7]].map(words);
      return { full: names.map(canon), tails: names.flatMap((ws) => ws.slice(1).map((_, i) => canon(ws.slice(i + 1)))) };
    });
    KEYS.set(index, (k = { states, towns }));
  }
  return k;
}

/** The towns the query names: a whole name (or another spelling) first, then names that start with it, then
 *  names a later word of which starts with it; the most wards first within each; a state named narrows them;
 *  at most three. */
export function findTowns(index: TownIndex, query: string): TownHit[] {
  const keys = keysOf(index);
  let text = ` ${words(query).join(' ')} `;
  const states = new Set<string>();
  for (const [st, c] of keys.states) {
    if (text.includes(c)) {
      states.add(st);
      text = text.replace(c, ' ');
    }
  }
  const q = canon(words(text).filter((w) => !FILLER.has(w)));
  if (q.length < MIN_KEY) return [];
  const ranked: [number, TownRow][] = [];
  index.towns.forEach((t, i) => {
    if (states.size && !states.has(t[1])) return;
    const { full, tails } = keys.towns[i];
    const rank = full.includes(q) ? 0 : full.some((f) => f.startsWith(q)) ? 1 : tails.some((f) => f.startsWith(q)) ? 2 : -1;
    if (rank >= 0) ranked.push([rank, t]);
  });
  return ranked.sort((a, b) => a[0] - b[0] || b[1][2] - a[1][2]).slice(0, MAX_HITS).map(([rank, t]) => ({
    name: t[0], state: t[1], wards: index.cities[t[8]]?.[0] || t[2], bbox: [t[3], t[4], t[5], t[6]],
    layer: index.layer, city: t[8], cityName: index.cities[t[8]]?.[1] ?? '', exact: rank === 0,
  }));
}

/** The map a town opens: its city ward map, or the all-India ward map framed on it. */
export function townHref(h: TownHit): string {
  return h.city ? `/view/${encodeURIComponent(h.city)}` : `/view/${encodeURIComponent(h.layer)}?bbox=${h.bbox.join(',')}`;
}

const place = (h: TownHit) => (h.state ? `${esc(h.name)}, ${esc(h.state)}` : esc(h.name));
const wardsText = (n: number) => `${n.toLocaleString('en-IN')} ward${n === 1 ? '' : 's'}`;

/** The answer card above the search results: one town, or a short list of them; '' for none. */
export function townsHtml(hits: TownHit[]): string {
  if (!hits.length) return '';
  if (hits.length === 1) {
    const [h] = hits;
    const on = h.city ? `On the ${esc(h.cityName)} ward map` : 'On the all-India ward map (Swachh Bharat Mission)';
    return `<p class="ward-answer__title">${place(h)}: <strong>${wardsText(h.wards)}</strong></p>` +
      `<p class="ward-answer__meta">${on}</p>` +
      `<a class="btn btn--fill ward-answer__go" href="${esc(townHref(h))}">View map</a>`;
  }
  return answerListHtml('Towns matching your search', hits.map(townItemHtml));
}

/** One town in a list of answers. */
export function townItemHtml(h: TownHit): string {
  return `<li><a href="${esc(townHref(h))}">${esc(h.name)}</a> <span class="ward-answer__meta">${h.state ? `${esc(h.state)}, ` : ''}${wardsText(h.wards)}</span></li>`;
}

/** A list of answers under a title (items are already escaped HTML). */
export function answerListHtml(title: string, items: string[]): string {
  return `<p class="ward-answer__title">${esc(title)}</p><ul class="ward-answer__list">${items.join('')}</ul>`;
}
