// Wards of the towns in the home search: "Chamunda Vihar" answers "Chamunda Vihar is ward 12 in Kashipur" and
// "ward 12 panaji" answers Panaji's ward 12, each with a link that opens the ward map framed on the ward. A name is
// looked up in /ward-search/<first letters of its key>.json (a few KB, buildWardShards), a number in the
// town's /town-wards/<town id>.json. A town with its own city ward map is left to that map's own answers
// (ward-names.ts, ward-answer.ts). Pure: main.ts owns the DOM and fetch.
import { escapeHtml as esc } from '../../shared/format.mjs';
import { placeKey, placeWords, wardKeys } from '../../shared/place-names.mjs';
import { type TownHit, type TownIndex, type WardEntry, answerListHtml, mapName, shardFor, townReadings, townsInQuery, wardsText } from './town-names';

const MIN_KEY = 4;
const MAX_HITS = 3;
const FILLER = new Set(['ward', 'wards', 'map', 'of', 'in', 'the', 'area', 'town', 'city', 'no', 'number', 'where', 'is']);

export type TownWard = { name: string; no: string; town: string; state: string; townWards: number; layer: string; bbox: [number, number, number, number] };
/** A ward name query: its key, the file it is in, and the towns it names (empty: any town). */
export type WardQuery = { q: string; shard: string; towns: Map<string, TownHit> };

/** What a query asks for by ward name: with each town it names taken out in turn ("indira nagar dehradun"),
 *  then the whole of it, since a ward's name can hold a town's ("Gobind Nagar": there is a town called Nagar). Each
 *  with too little of a name left, or no file to look in, is left out. */
export function wardQueries(index: TownIndex, raw: string): WardQuery[] {
  const out: WardQuery[] = [];
  const add = (rest: string[], towns: TownHit[]) => {
    const q = placeKey(rest.filter((w) => !FILLER.has(w)));
    const shard = q.length >= MIN_KEY ? shardFor(index, q) : '';
    if (shard && !out.some((x) => x.q === q && x.towns.size === towns.length)) {
      out.push({ q, shard, towns: new Map(towns.filter((t) => !t.city).map((t) => [t.id, t])) });
    }
  };
  for (const r of townReadings(index, raw)) add(r.rest, r.towns);
  add(placeWords(raw), []);
  return out;
}

/** The first of the queries that finds a ward, in the files fetched for them (by shard). */
export function findTownWardsIn(files: Record<string, WardEntry[] | null>, qs: WardQuery[], index: TownIndex): TownWard[] {
  for (const wq of qs) {
    const hits = findTownWards(files[wq.shard] ?? [], wq, index);
    if (hits.length) return hits;
  }
  return [];
}

/** The wards whose name the query names: a whole name (or comma part) first, then names that start with it, then
 *  names a later word of which starts with it; in the towns the query names, if any; at most three. */
export function findTownWards(entries: WardEntry[], wq: WardQuery, index: TownIndex): TownWard[] {
  const byId = townsById(index);
  const ranked: [number, WardEntry][] = [];
  for (const e of entries) {
    if (wq.towns.size && !wq.towns.has(e[0])) continue;
    const keys = wardKeys(e[2]);
    const whole = placeKey(placeWords(e[2]));
    const rank = keys.includes(wq.q) ? 0 : whole.startsWith(wq.q) ? 1 : keys.some((k) => k.startsWith(wq.q)) ? 2 : -1;
    if (rank >= 0 && byId.has(e[0])) ranked.push([rank, e]);
  }
  const once = new Set<string>();
  const out: TownWard[] = [];
  for (const [, e] of ranked.sort((a, b) => a[0] - b[0] || (byId.get(b[1][0])![2] - byId.get(a[1][0])![2]))) {
    const key = `${e[0]}|${e[1]}|${e[2]}`;
    if (once.has(key)) continue;
    once.add(key);
    out.push(townWard(byId.get(e[0])!, e[1], e[2], [e[3], e[4], e[5], e[6]]));
    if (out.length === MAX_HITS) break;
  }
  return out;
}

const BY_ID = new WeakMap<TownIndex, Map<string, TownIndex['towns'][number]>>();
function townsById(index: TownIndex) {
  let m = BY_ID.get(index);
  if (!m) BY_ID.set(index, (m = new Map(index.towns.map((t) => [t[10], t]))));
  return m;
}

function townWard(t: TownIndex['towns'][number], no: string, name: string, bbox: [number, number, number, number]): TownWard {
  return { name, no, town: t[0], state: t[1], townWards: t[2], layer: t[9], bbox };
}

/** "ward 12 panaji": the ward number and the towns the rest names (those with no city ward map of their own);
 *  null for any other query. */
export function townWardNumberQuery(index: TownIndex, raw: string): { no: string; towns: TownHit[] } | null {
  const ws = placeWords(raw);
  if (!ws.some((w) => w === 'ward' || w === 'wards')) return null;
  const nos = ws.filter((w) => /^\d{1,3}$/.test(w));
  if (nos.length !== 1) return null;
  const { towns } = townsInQuery(index, ws.filter((w) => w !== nos[0]).join(' '), true);
  const own = towns.filter((t) => !t.city);
  return own.length ? { no: String(Number(nos[0])), towns: own.slice(0, MAX_HITS) } : null;
}

/** A town's ward by its number, from its /town-wards/<id>.json; null when it has no such ward. */
export function wardByNumber(wards: [string, string, number, number, number, number][], town: TownHit, no: string): TownWard | null {
  const w = wards.find((x) => x[0] === no);
  return w ? { name: w[1], no, town: town.name, state: town.state, townWards: town.wards, layer: town.layer, bbox: [w[2], w[3], w[4], w[5]] } : null;
}

export const townWardHref = (w: TownWard) => `/view/${encodeURIComponent(w.layer)}?bbox=${w.bbox.join(',')}`;
const where = (w: TownWard) => (w.state ? `${esc(w.town)}, ${esc(w.state)}` : esc(w.town));

/** One ward in a list of answers. */
export function townWardItemHtml(w: TownWard): string {
  const label = w.name || `Ward ${w.no}`;
  return `<li><a href="${esc(townWardHref(w))}">${esc(label)}</a> <span class="ward-answer__meta">${w.no && w.name ? `ward ${esc(w.no)}, ` : ''}${where(w)}</span></li>`;
}

/** The answer card for wards found by name or number: one ward, or a short list; '' for none. */
export function townWardsHtml(hits: TownWard[]): string {
  if (!hits.length) return '';
  if (hits.length > 1) return answerListHtml('Wards matching your search', hits.map(townWardItemHtml));
  const [w] = hits;
  const title = w.name && w.no ? `${esc(w.name)} is <strong>ward ${esc(w.no)}</strong> in ${esc(w.town)}`
    : w.name ? `${esc(w.name)} is a ward in <strong>${esc(w.town)}</strong>`
      : `<strong>Ward ${esc(w.no)}</strong>, ${esc(w.town)}`;
  return `<p class="ward-answer__title">${title}</p>` +
    `<p class="ward-answer__meta">${w.state ? `${esc(w.state)}, ` : ''}1 of ${wardsText(w.townWards)} on ${esc(mapName(w.layer))}</p>` +
    `<a class="btn btn--fill ward-answer__go" href="${esc(townWardHref(w))}">View map</a>`;
}
