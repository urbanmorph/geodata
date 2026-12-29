// What the home search says when neither a layer, a ward nor a town answers: a place anywhere in India; a layer at a
// place ("goa landslide"); the nearest thing we know (the town a colony is in); the same again for the closest real
// spelling, or for a name typed in an Indian script. Pure but for the places it is handed; main.ts owns the DOM.
import { findUrl } from './map-search';
import { closest, closestBySound, namesOf, type Names } from './closest';
import { holds, middle, type Bbox, type PlaceHit, type Places } from './place-search';
import { hasIndic, toLatin } from '../../shared/indic.mjs';
import { nameKey, placeWords } from '../../shared/place-names.mjs';
import { escapeHtml as esc } from '../../shared/format.mjs';

/** `primary`: what the layer is about; `body`: everything else it is found by (catalog-filter.ts). */
export type LayerRow = { id: string; title: string; href: string; primary: string; body: string };
export type HomeDeps = {
  places: Places;
  rows: LayerRow[];
  /** The map each layer covers. */
  extents: Record<string, Bbox>;
  spelling: () => Promise<Spelling>;
};
/** What the names of places and layers say about words. Built only when a search as typed finds nothing. */
export type Spelling = {
  /** Every state, district, town and taluka; the first `major` are the states and districts. */
  names: Names;
  major: Names;
  /** The words layers are about. */
  words: Names;
  /** Words some place or layer has: not a slip. */
  known: Set<string>;
  /** Words of any layer's text. */
  inLayers: Set<string>;
  /** A word many places have in their names ("nagar", "east") tells none of them apart. */
  common: (word: string) => boolean;
};
export type HomeAnswer = { read: string } & (
  | { kind: 'places'; places: PlaceHit[] }
  | { kind: 'layers'; topic: string; place: PlaceHit; rows: LayerRow[] }
  | { kind: 'near'; place: PlaceHit }
  /** Only the spelling was wrong: `read` is what to search the layers for. */
  | { kind: 'reads' });

const MAX_LAYERS = 4;
const COMMON = 12;
const HOME = 'https://bharatlas.com';
const ADMIN = ['lgd_states', 'lgd_districts', 'lgd_subdistricts'];
const SETTLED = ['lgd_states', 'lgd_districts', 'sbm_wards'];

/** `places`: the names of place-names.json, state and district names first; `major`: how many of them those are. */
export function spellingOf({ names: places, major }: { names: string[]; major: number }, rows: LayerRow[]): Spelling {
  const words = new Set(rows.flatMap((r) => placeWords(r.primary)));
  const uses = new Map<string, number>();
  for (const p of places) for (const w of new Set(placeWords(p))) uses.set(w, (uses.get(w) ?? 0) + 1);
  return {
    names: namesOf(places), major: namesOf(places.slice(0, major)), words: namesOf(words),
    known: new Set([...words, ...uses.keys()]), inLayers: new Set([...words, ...rows.flatMap((r) => placeWords(r.body))]),
    common: (w) => (uses.get(w) ?? 0) > COMMON,
  };
}

/** Is the layer about every one of these words? A short word must be a whole one ("crz"), a longer one may start one. */
function about(row: LayerRow, words: string[]): boolean {
  const hay = placeWords(row.primary);
  return words.every((w) => hay.some((h) => h === w || (w.length >= 5 && h.startsWith(w)) || (w.length > 4 && w === `${h}s`)));
}

/** "krishna river", "vythiri taluk": a place, and what one is called. */
async function calledSo(query: string, d: HomeDeps): Promise<HomeAnswer | null> {
  const ws = placeWords(query);
  if (ws.length < 2) return null;
  for (const [word, rest] of [[ws[ws.length - 1], ws.slice(0, -1)], [ws[0], ws.slice(1)]] as [string, string[]][]) {
    const labels = d.places.labelsOf(word);
    if (!labels.length) continue;
    const places = (await d.places.find(rest.join(' '), { only: (p) => labels.includes(p.label) })).filter((p) => p.exact);
    if (places.length) return { kind: 'places', read: query, places };
  }
  return null;
}

/** "goa landslide", "chennai geology map": a big place at the start or the end, and layers about the rest that cover
 *  it. When no layer is about all of the rest, one word that other layers do use may go. */
async function layersAt(query: string, d: HomeDeps, s: Spelling): Promise<HomeAnswer | null> {
  const ws = placeWords(query);
  for (let n = Math.min(3, ws.length - 1); n >= 1; n--) {
    for (const [name, rest] of [[ws.slice(-n), ws.slice(0, -n)], [ws.slice(0, n), ws.slice(n)]]) {
      if (name.join('').length < 3 || (n === 1 && s.common(name[0])) || !rest.some((w) => w.length >= 3 && /[a-z]/.test(w))) continue;
      const topics = [rest, ...(rest.length > 1 ? rest.map((w, i) => (s.inLayers.has(w) ? rest.filter((_, j) => j !== i) : [])) : [])]
        .filter((t) => t.some((w) => w.length >= 3));
      const found = topics.map((t) => ({ t, rows: d.rows.filter((r) => about(r, t)) })).find((x) => x.rows.length);
      if (!found) continue;
      const place = await d.places.bigNamed(name.join(' '), { only: (p) => p.where });
      if (!place) continue;
      const rows = found.rows.filter((r) => d.extents[r.id] && holds(d.extents[r.id], middle(place.bbox)));
      if (rows.length) return { kind: 'layers', read: query, topic: found.t.join(' '), place, rows: rows.slice(0, MAX_LAYERS) };
    }
  }
  return null;
}

/** The part of an address we know: the last state, district or town named in it, in its longest form (an address
 *  ends with its town, so a town counts only there). A taluka or river that shares a colony's name says nothing. */
async function nearest(query: string, d: HomeDeps, s: Spelling, layers = SETTLED): Promise<HomeAnswer | null> {
  const ws = placeWords(query);
  if (ws.length < 2) return null;
  for (let end = ws.length; end >= 1; end--) {
    for (let n = Math.min(3, end, ws.length - 1); n >= 1; n--) {
      const name = ws.slice(end - n, end);
      if (name.join('').length < 4 || /^\d/.test(name[0]) || (n === 1 && s.common(name[0]))) continue;
      const place = await d.places.bigNamed(name.join(' '), { only: (p) => layers.includes(p.layer) && (p.label !== 'Town' || end === ws.length) });
      if (place) return { kind: 'near', read: query, place };
    }
  }
  return null;
}

/** The query with its spelling put right, or null when nothing changes. All of it may be any place's name or a
 *  layer's word; a word among others is put right only to a state, a district or a layer's word, or a colony we
 *  do not know would turn into some far town. */
export function respell(query: string, s: Spelling): string | null {
  const whole = closest(query, [...s.words, ...s.names]);
  if (whole) return whole;
  const ws = placeWords(query);
  const fixed = ws.map((w) => (s.known.has(w) || /\d/.test(w) ? w : closest(w, [...s.major, ...s.words]) ?? w));
  return fixed.join() === ws.join() ? null : fixed.join(' ');
}

/** "Bandakpur, Damoh": the villages or talukas a comma search names, where the rest of it says they are. The town
 *  after the comma is where, not what was asked. */
export async function placeInAddress(raw: string, places: Places): Promise<PlaceHit[]> {
  const [first, ...rest] = raw.split(',');
  if (!rest.some((r) => r.trim())) return [];
  const found = await places.find(raw, { only: (p) => p.where && !SETTLED.includes(p.layer) });
  return found.filter((p) => p.exact && nameKey(p.name) === nameKey(first));
}

/** `layers`: how many layers the search found. */
export async function homeAnswer(raw: string, d: HomeDeps, layers: number): Promise<HomeAnswer | null> {
  const indic = hasIndic(raw);
  let q = (indic ? toLatin(raw) : raw).trim();
  if (indic) {
    const { names, major, words } = await d.spelling();
    // only the words that were in an Indian script are read by sound
    q = raw.split(/[\s,]+/).filter(Boolean).map((w) => {
      const latin = toLatin(w);
      return !hasIndic(w) || /\d/.test(latin) ? latin : closestBySound(latin, [words, 1], [major, 7], [names, 7]) ?? latin;
    }).join(' ');
  }
  if (!/[a-z]{3}|\d{5}/i.test(q)) return null;
  const key = nameKey(q);
  // Beside layers, one word is answered only by a big place; more may say where a village is.
  const places = await d.places.find(q, { bigOnly: layers > 0 && placeWords(q).length < 2 }).catch((e) => { if (layers) throw e; return [] as PlaceHit[]; });
  // found by its own name, not by a code or another column that happens to read the same
  const whole = places.filter((p) => p.exact && key.includes(nameKey(p.name)));
  if (layers) { // beside layers, only a state, district or taluka of the very name, or a place named with where it is
    const more = whole.filter((p) => ADMIN.includes(p.layer) || (p.where && key !== nameKey(p.name)));
    return more.length ? { kind: 'places', read: q, places: more.slice(0, 3) } : null;
  }
  if (whole.length) return { kind: 'places', read: q, places: whole };
  const s = await d.spelling();
  const direct = async (text: string): Promise<HomeAnswer | null> => {
    const at = (await calledSo(text, d)) ?? (await layersAt(text, d, s));
    if (at) return at;
    const loose = await d.places.loose(text);
    return loose ? { kind: 'places', read: text, places: [loose] } : null;
  };
  const found = await direct(q);
  if (found) return found;
  if (key.length >= 4 && places.some((p) => p.exact)) return { kind: 'places', read: q, places: places.filter((p) => p.exact) };
  const fixed = respell(q, s);
  if (fixed) {
    const words = placeWords(fixed);
    const named = (await d.places.find(fixed)).filter((p) => p.exact && nameKey(fixed).includes(nameKey(p.name)));
    if (named.length) return { kind: 'places', read: fixed, places: named };
    const again = await direct(fixed);
    if (again) return again;
    if (d.rows.some((r) => about(r, words))) return { kind: 'reads', read: fixed };
  } else if (indic && d.rows.some((r) => about(r, placeWords(q)))) return { kind: 'reads', read: q };
  if (places.length && !places[0].exact) return { kind: 'places', read: q, places };
  return (await nearest(raw, d, s)) ?? (fixed || indic ? nearest(fixed ?? q, d, s, ['lgd_states']) : null);
}

/** The ward map of a town of this name, or null: towns are on one of several (town-names.ts). */
export type WardsOf = (p: PlaceHit) => string | null;
/** The map of the place's own layer, opened on it. */
const ownMap = (p: PlaceHit, wardsOf: WardsOf): string => p.label === 'Town'
  ? wardsOf(p) ?? `/view/${encodeURIComponent(p.layer)}?bbox=${p.bbox.join(',')}` // its wards, framed
  : findUrl(`${HOME}/view/${encodeURIComponent(p.layer)}`, p);
/** A layer's map, taken to the place. */
export const mapAt = (href: string, p: PlaceHit): string => findUrl(new URL(href, HOME).href, p, true);
const nameAnd = (p: PlaceHit): string => (p.context ? `${p.name}, ${p.context}` : p.name);

/** The answer card, '' for none. `raw`: what was typed, to say when it was read as something else.
 *  `wardsOf`: the ward map of a town of this name, which says more than its district's outline. */
export function homeAnswerHtml(a: HomeAnswer | null, raw: string, wardsOf: WardsOf = () => null): string {
  if (!a || a.kind === 'reads') return '';
  const typed = placeWords(toLatin(raw)).join(' ');
  const note = placeWords(a.read).join(' ') === typed && !hasIndic(raw) ? '' : `<p class="ward-answer__meta">Showing "${esc(a.read)}" for "${esc(raw.trim())}"</p>`;
  if (a.kind === 'layers') {
    return note + `<p class="ward-answer__title">${esc(a.topic[0].toUpperCase() + a.topic.slice(1))} in <strong>${esc(a.place.name)}</strong></p><ul class="ward-answer__list">` +
      a.rows.map((r) => `<li><a href="${esc(mapAt(r.href, a.place))}">${esc(r.title)}</a></li>`).join('') + '</ul>';
  }
  if (a.kind === 'near') {
    const wards = wardsOf(a.place);
    return `<p class="ward-answer__title">We know <strong>${esc(a.place.name)}</strong>, but not the exact place you typed</p>` +
      `<p class="ward-answer__meta">To see the ward or village you are in now, use <button type="button" class="ward-answer__find" data-find-ward>Find my ward</button></p>` +
      `<a class="btn btn--fill ward-answer__go" href="${esc(wards ?? ownMap(a.place, wardsOf))}">${wards ? 'View wards' : 'View map'}</a>`;
  }
  if (a.places.length === 1) {
    const [p] = a.places;
    return note + `<p class="ward-answer__title"><strong>${esc(p.name)}</strong></p>` +
      `<p class="ward-answer__meta">${esc([p.label, p.context].filter(Boolean).join(', '))}</p>` +
      `<a class="btn btn--fill ward-answer__go" href="${esc(ownMap(p, wardsOf))}">View map</a>`;
  }
  return note + placesHtml(a.places, wardsOf);
}

const placesHtml = (places: PlaceHit[], wardsOf: WardsOf): string => '<ul class="ward-answer__list">' + places.map((p) =>
  `<li><a href="${esc(ownMap(p, wardsOf))}">${esc(nameAnd(p))}</a> <span class="ward-answer__kind">${esc(p.label)}</span></li>`).join('') + '</ul>';

/** The states and districts of the very name searched, to list under the towns and wards of that name ("Kolar" is
 *  a town, a ward of Bhopal and a district); '' for none. */
export async function bigPlacesHtml(raw: string, places: Places): Promise<string> {
  const found = (await places.find(raw, { bigOnly: true, only: (p) => p.layer === 'lgd_states' || p.layer === 'lgd_districts' }))
    .filter((p) => p.exact && nameKey(raw).includes(nameKey(p.name)));
  return found.length ? placesHtml(found, () => null) : '';
}
