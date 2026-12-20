// Towns in the home search: "Panaji" answers "Panaji, Goa: 31 wards" above the results, with a link that opens
// the ward map that holds it (the all-India sbm_wards, or West Bengal's wb_amrut_wards) framed on the town
// (/view/sbm_wards?bbox=...). A town with its own city ward map (Lucknow) links that map instead, since the
// layer's own notes say to prefer it. The towns come from shared/town_index.json (scripts/build_town_index.py);
// prerender resolves the city maps and writes /town-index.json, fetched the first time a search needs it, and
// the ward files the ward search reads (buildWardShards, town-wards.ts). Pure: main.ts owns the DOM and fetch.
// No imports but shared code: prerender (plain Node) loads this file too.
import { escapeHtml as esc } from '../../shared/format.mjs';
import { placeKey as canon, placeTokens, placeWords as words, wardKeys } from '../../shared/place-names.mjs';

export type Bbox = [number, number, number, number];
/** shared/town_index.json: [name, state, wards, w, s, e, n, other spellings, layer (index into layers), id]. */
export type RawTownRow = [string, string, number, number, number, number, number, string[], number, string];
export type RawTownIndex = { layers: string[]; towns: RawTownRow[] };
/** shared/town_wards.json: each town's wards, [number, name, w, s, e, n], by town id. */
export type RawTownWards = { towns: Record<string, [string, string, number, number, number, number][]> };
/** /town-index.json: [name, state, wards, w, s, e, n, other spellings, city ward map id or '', layer, id] per
 *  town; each city ward map's ward count and city; the ward search files there are (shards). */
export type TownRow = [string, string, number, number, number, number, number, string[], string, string, string];
/** cityTowns: each city ward map's town, the one that opens it or another map of its city (prerender only). */
export type TownIndex = { towns: TownRow[]; cities: Record<string, [number, string]>; shards: string[]; cityTowns?: Record<string, string> };
/** city: the city ward map's id ('' for none), cityName: its city (Mysuru for the town Mysore). */
export type TownHit = {
  name: string; state: string; wards: number; bbox: Bbox; layer: string; city: string; cityName: string;
  id: string; exact: boolean;
};
/** shared/town_localities.json: each town's localities, [name, ward number, source, w, s, e, n, {city ward map:
 *  its ward number there}?], by town id (c-<map>: a city ward map's city); source s Swachh Bharat Mission,
 *  w West Bengal AMRUT, o OpenStreetMap. */
export type LocalityRow = [string, string, string, number, number, number, number, Record<string, string>?];
export type RawTownLocalities = { towns: Record<string, LocalityRow[]> };
/** One entry of a /ward-search/<shard>.json file: [town id, ward number, ward name, w, s, e, n], and after it a
 *  locality's source and {city ward map: its ward number there} (a ward has neither). */
export type WardEntry = [string, string, string, number, number, number, number, string?, Record<string, string>?];

const MIN_KEY = 4;
const MAX_HITS = 3;
const FILLER = new Set(['ward', 'wards', 'map', 'maps', 'of', 'in', 'the', 'town', 'city', 'municipal', 'municipality',
  'corporation', 'council', 'list', 'boundary', 'boundaries', 'no', 'number']);

/** The index the page reads: each town with the city ward map that covers it (the city's name in the town's, its
 *  state the same, the town's centre inside the map), the city's current map first (ward-places order); and a
 *  town for each city no town opens a map of (Kolkata, on no map of many towns), opening its first map. */
export function buildTownIndex(raw: RawTownIndex, places: Record<string, { city: string; stateName: string }>,
  bboxes: Record<string, Bbox>, rowsOf: Record<string, number>, shards: string[] = []): TownIndex {
  const cities: Record<string, [number, string]> = {};
  const towns = raw.towns.map((t): TownRow => {
    const [name, state, wards, w, s, e, n, aka, layer, id] = t;
    const cx = (w + e) / 2;
    const cy = (s + n) / 2;
    const key = canon(words(name));
    const city = Object.entries(places).find(([cid, p]) => {
      const b = bboxes[cid];
      return b && p.stateName === state && key.includes(canon(words(p.city)))
        && cx >= b[0] && cx <= b[2] && cy >= b[1] && cy <= b[3];
    })?.[0] ?? '';
    if (city) cities[city] = [rowsOf[city] ?? 0, places[city].city];
    return [name, state, wards, w, s, e, n, aka ?? [], city, raw.layers[layer] ?? '', id];
  });
  const cityKey = (cid: string) => `${places[cid].city}|${places[cid].stateName}`;
  const opens = new Map(towns.filter((t) => t[8]).map((t) => [cityKey(t[8]), t[10]]));
  for (const [cid, p] of Object.entries(places)) {
    const b = bboxes[cid];
    if (!b || opens.has(cityKey(cid))) continue;
    towns.push([p.city, p.stateName, rowsOf[cid] ?? 0, ...b, [], cid, cid, `c-${cid}`]);
    cities[cid] = [rowsOf[cid] ?? 0, p.city];
    opens.set(cityKey(cid), `c-${cid}`);
  }
  const cityTowns = Object.fromEntries(Object.keys(places).filter((cid) => opens.has(cityKey(cid)))
    .map((cid) => [cid, opens.get(cityKey(cid))!]));
  return { towns, cities, shards, cityTowns };
}

/** The ward search files: each named ward and each locality under the first two letters of each key it is found
 *  by (wardKeys), a file bigger than SHARD_BYTES split by the next letter ("ma" into "mah", "man"..., up to
 *  four letters), so a keystroke fetches a few KB; the wards of a town with its own city ward map left out (its city map answers
 *  them), its localities kept (they open that map). */
export const SHARD_BYTES = 40_000;
// The longest a file's letters go: no longer than the shortest query (MIN_KEY), so a query's file holds every
// key that starts with it.
const MAX_SHARD_LEN = MIN_KEY;
export function buildWardShards(raw: RawTownWards, index: TownIndex, localities: RawTownLocalities = { towns: {} }): Record<string, WardEntry[]> {
  const withCityMap = new Set(index.towns.filter((t) => t[8]).map((t) => t[10]));
  const byLen = (len: number, entries: [WardEntry, string[]][]) => {
    const out: Record<string, [WardEntry, string[]][]> = {};
    for (const [e, keys] of entries) {
      for (const shard of new Set(keys.filter((k) => k.length >= len).map((k) => k.slice(0, len)))) (out[shard] ??= []).push([e, keys]);
    }
    return out;
  };
  const all: [WardEntry, string[]][] = [];
  for (const [id, wards] of Object.entries(raw.towns)) {
    if (withCityMap.has(id)) continue;
    for (const [no, name, w, s, e, n] of wards) if (name) all.push([[id, no, name, w, s, e, n], wardKeys(name)]);
  }
  // a locality only a city ward map holds (town c-<map>) goes to the town that opens that map's city
  const towns = new Set(index.towns.map((t) => t[10]));
  for (const [raw, locs] of Object.entries(localities.towns)) {
    const id = raw.startsWith('c-') ? index.cityTowns?.[raw.slice(2)] : raw;
    if (!id || !towns.has(id)) continue;
    for (const [name, no, src, w, s, e, n, cityNos] of locs) {
      all.push([cityNos ? [id, no, name, w, s, e, n, src, cityNos] : [id, no, name, w, s, e, n, src], wardKeys(name)]);
    }
  }
  const out: Record<string, WardEntry[]> = {};
  // A shard's entries, with only the keys it holds; too big, they go by the next letter into files of their own,
  // a key no longer than the shard staying in the shard's file.
  const fill = (shard: string, entries: [WardEntry, string[]][]) => {
    const plain = entries.map(([e]) => e);
    if (shard.length >= MAX_SHARD_LEN || JSON.stringify(plain).length <= SHARD_BYTES) { out[shard] = plain; return; }
    for (const [sub, es] of Object.entries(byLen(shard.length + 1, entries))) {
      fill(sub, es.map(([e, keys]): [WardEntry, string[]] => [e, keys.filter((k) => k.startsWith(sub))]));
    }
    const short = entries.filter(([, keys]) => keys.some((k) => k.length === shard.length)).map(([e]) => e);
    if (short.length) out[shard] = short;
  };
  for (const [shard, entries] of Object.entries(byLen(2, all))) {
    fill(shard, entries.map(([e, keys]): [WardEntry, string[]] => [e, keys.filter((k) => k.startsWith(shard))]));
  }
  return out;
}

/** The file a ward key is in: the one of its first letters, the most letters there is a file for (a file split
 *  by its next letter has its own); '' when there is none. */
export function shardFor(index: TownIndex, key: string): string {
  for (let len = Math.min(MAX_SHARD_LEN, key.length); len >= 2; len--) {
    if (index.shards.includes(key.slice(0, len))) return key.slice(0, len);
  }
  return '';
}

// Each town's keys, its name's words and the states, worked out once per index (a search runs on every
// keystroke): per name and other spelling, the whole name's key and the keys of its later words onwards
// ("Bengaluru" of "Bruhat Bengaluru").
type Keys = {
  states: [string, string][]; towns: { full: string[]; tails: string[] }[];
  byPhrase: Map<string, number[]>; longest: number;
};
const KEYS = new WeakMap<TownIndex, Keys>();
function keysOf(index: TownIndex): Keys {
  let k = KEYS.get(index);
  if (!k) {
    const states = [...new Set(index.towns.map((t) => t[1]).filter(Boolean))]
      .map((st): [string, string] => [st, ` ${words(st).join(' ')} `]);
    const byPhrase = new Map<string, number[]>();
    let longest = 1;
    const towns = index.towns.map((t, i) => {
      const names = [t[0], ...t[7]].map(words);
      for (const ws of names) {
        const phrase = ws.join(' ');
        if (phrase) (byPhrase.get(phrase) ?? byPhrase.set(phrase, []).get(phrase)!).push(i);
        longest = Math.max(longest, ws.length);
      }
      return { full: names.map(canon), tails: names.flatMap((ws) => ws.slice(1).map((_, j) => canon(ws.slice(j + 1)))) };
    });
    KEYS.set(index, (k = { states, towns, byPhrase, longest }));
  }
  return k;
}

/** The query's words and commas with any state it names taken out (and those states). */
function withoutStates(index: TownIndex, query: string): { text: string; states: Set<string> } {
  let text = ` ${placeTokens(query).join(' ')} `;
  const states = new Set<string>();
  for (const [st, c] of keysOf(index).states) {
    if (text.includes(c)) {
      states.add(st);
      text = text.replace(c, ' ');
    }
  }
  return { text, states };
}

/** The towns the query names: a whole name (or another spelling) first, then names that start with it, then
 *  names a later word of which starts with it; the most wards first within each; a state named narrows them;
 *  at most three. Failing that, an address's first comma part that is a whole town name ("Krishna Nagar,
 *  Panaji"), not as the whole answer (exact: false), so a ward or locality the address names comes first. */
export function findTowns(index: TownIndex, query: string): TownHit[] {
  const keys = keysOf(index);
  const { text, states } = withoutStates(index, query);
  const ranked: [number, TownRow][] = [];
  const rank = (q: string, loose: boolean) => {
    if (q.length < MIN_KEY) return;
    index.towns.forEach((t, i) => {
      if (states.size && !states.has(t[1])) return;
      const { full, tails } = keys.towns[i];
      const r = full.includes(q) ? 0 : !loose ? -1
        : full.some((f) => f.startsWith(q)) ? 1 : tails.some((f) => f.startsWith(q)) ? 2 : -1;
      if (r >= 0) ranked.push([r, t]);
    });
  };
  const named = (part: string) => canon(words(part).filter((w) => !FILLER.has(w)));
  rank(named(text), true);
  const whole = ranked.length > 0;
  const parts = text.split(',');
  for (let p = 0; !ranked.length && parts.length > 1 && p < parts.length; p++) rank(named(parts[p]), false);
  return ranked.sort((a, b) => a[0] - b[0] || b[1][2] - a[1][2]).slice(0, MAX_HITS)
    .map(([r, t]) => townHit(index, t, whole && r === 0));
}

function townHit(index: TownIndex, t: TownRow, exact: boolean): TownHit {
  return {
    name: t[0], state: t[1], wards: index.cities[t[8]]?.[0] || t[2], bbox: [t[3], t[4], t[5], t[6]],
    layer: t[9], city: t[8], cityName: index.cities[t[8]]?.[1] ?? '', id: t[10], exact,
  };
}

/** What a query asks of a town's wards: the rest of it (its words and commas) once a town (a whole town name in
 *  it) and any state are taken out, with the towns it names; each reading in turn, the longest town name first.
 *  "chamunda vihar kashipur" asks for "chamunda vihar" in Kashipur. A query that is only a town has none, unless
 *  `alone`. */
export function townReadings(index: TownIndex, query: string, alone = false): { rest: string[]; towns: TownHit[] }[] {
  const keys = keysOf(index);
  const { text, states } = withoutStates(index, query);
  const ws = text.split(' ').filter(Boolean); // words and commas: a town's name never spans a comma
  const out: { rest: string[]; towns: TownHit[] }[] = [];
  for (let len = Math.min(keys.longest, ws.length); len >= 1; len--) {
    for (let i = 0; i + len <= ws.length; i++) {
      const hits = (keys.byPhrase.get(ws.slice(i, i + len).join(' ')) ?? [])
        .map((j) => index.towns[j]).filter((t) => !states.size || states.has(t[1]));
      if (!hits.length) continue;
      const rest = [...ws.slice(0, i), ...ws.slice(i + len)];
      // the query is the town itself: that is findTowns' answer, unless the caller asks for it ("ward 12 panaji")
      if (!alone && !rest.some((w) => w !== ',' && !FILLER.has(w))) continue;
      out.push({ rest, towns: hits.map((t) => townHit(index, t, true)) });
    }
  }
  return out;
}

/** The first reading of a query (townReadings), or the whole of it with no town. */
export function townsInQuery(index: TownIndex, query: string, alone = false): { rest: string[]; towns: TownHit[] } {
  return townReadings(index, query, alone)[0] ?? { rest: words(withoutStates(index, query).text), towns: [] };
}

/** The map a town opens: its city ward map, or the ward map that holds it framed on it. */
export function townHref(h: TownHit): string {
  return h.city ? `/view/${encodeURIComponent(h.city)}` : `/view/${encodeURIComponent(h.layer)}?bbox=${h.bbox.join(',')}`;
}

/** The map a layer is called by in an answer. */
export const MAP_NAME: Record<string, string> = {
  sbm_wards: 'the all-India ward map (Swachh Bharat Mission)',
  wb_amrut_wards: 'the West Bengal ward map (AMRUT)',
  livingatlas_wards: 'the Living Atlas ward map (Esri India)',
};
export const mapName = (layer: string) => MAP_NAME[layer] ?? 'the ward map';

const place = (h: TownHit) => (h.state ? `${esc(h.name)}, ${esc(h.state)}` : esc(h.name));
export const wardsText = (n: number) => `${n.toLocaleString('en-IN')} ward${n === 1 ? '' : 's'}`;

/** The answer card above the search results: one town, or a short list of them; '' for none. */
export function townsHtml(hits: TownHit[]): string {
  if (!hits.length) return '';
  if (hits.length === 1) {
    const [h] = hits;
    const on = h.city ? `On the ${esc(h.cityName)} ward map` : `On ${esc(mapName(h.layer))}`;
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
