// Finds places all over India by name: states, districts, towns, talukas, villages, parks, rivers and stations, from
// two name-index files made of many layers (scripts/bake_place_index.py). The home search and every map's search box
// use it. The file of big places is read first; villages and stations only when it holds no whole name.
import { memoRetry } from './memo-retry';
import { openNameIndex, type NameIndex, type Place, type ReadRange } from './name-index';
import { nameKey, placeWords } from '../../shared/place-names.mjs';

export type Tier = { layer: string; label: string; place: boolean };
type IndexFile = Omit<NameIndex, 'search' | 'version'> & { tiers: Tier[] };
export type PlaceIndex = { version: number; big: IndexFile; small: IndexFile };
export type Bbox = [number, number, number, number];
/** A place, the layer whose map shows it and what one is called ("District"). `where`: a map can be taken to it. */
export type PlaceHit = Place & { layer: string; label: string; where: boolean };
export type PlaceOptions = {
  /** Only places whose middle is in here. */
  within?: Bbox;
  /** Only these. */
  only?: (p: PlaceHit) => boolean;
  max?: number;
  /** Read no villages, panchayats or stations: a second file. */
  bigOnly?: boolean;
};

export const middle = ([w, s, e, n]: Bbox): [number, number] => [(w + e) / 2, (s + n) / 2];
export const holds = (box: Bbox, [x, y]: [number, number]): boolean => x >= box[0] && x <= box[2] && y >= box[1] && y <= box[3];

/** One name in one place once: a block or panchayat named after its taluka or village adds nothing. Two villages of
 *  one name in a district are two places. */
function once(hits: PlaceHit[]): PlaceHit[] {
  const seen = new Map<string, PlaceHit>();
  return hits.filter((h) => {
    const id = `${placeWords(h.name).join(' ')}|${nameKey(h.context.split(',').slice(-2).join())}`;
    const had = seen.get(id);
    if (!had) seen.set(id, h);
    return !had || (had.layer === h.layer && had.context !== h.context);
  });
}

export function openPlaces(index: PlaceIndex, read?: ReadRange) {
  const files = [index.big, index.small].map((f) => {
    const ix = openNameIndex(f as unknown as NameIndex, read);
    const hit = (p: Place): PlaceHit => {
      const t = f.tiers[p.tier ?? 0];
      return { ...p, layer: t.layer, label: t.label, where: t.place };
    };
    const accept = (o: PlaceOptions) => (p: Place): boolean => {
      const h = hit(p);
      return (!o.within || holds(o.within, middle(h.bbox))) && (!o.only || o.only(h));
    };
    return {
      warm: ix.warm,
      find: async (q: string, o: PlaceOptions) => (await ix.search(q, { accept: accept(o), max: 24 })).map(hit),
      loose: async (q: string, o: PlaceOptions) => { const p = await ix.searchLoose(q, { accept: accept(o) }); return p && hit(p); },
    };
  });
  const [big, small] = files;
  const labels = new Set([index.big, index.small].flatMap((f) => f.tiers.map((t) => t.label)));
  return {
    /** What a word calls a place ("river", "taluk"): the labels it starts a word of. */
    labelsOf: (word: string): string[] => (word.length < 5 ? [] : [...labels].filter((l) => placeWords(l).some((w) => w.startsWith(word) || word === `${w}s`))),
    warm: () => big.warm(),
    /** Places of this name, the whole name and the bigger place first. */
    async find(query: string, o: PlaceOptions = {}): Promise<PlaceHit[]> {
      const max = o.max ?? 6;
      const a = await big.find(query, o);
      const whole = a.filter((h) => h.exact);
      if (whole.length || o.bigOnly) return once(whole.length ? whole : a).slice(0, max);
      const b = await small.find(query, o).catch((e) => { if (a.length) return []; throw e; });
      return once([...b.filter((h) => h.exact), ...a, ...b.filter((h) => !h.exact)]).slice(0, max);
    },
    /** Only a big place, by its whole name. */
    bigNamed: async (query: string, o: PlaceOptions = {}): Promise<PlaceHit | null> => (await big.find(query, o)).find((h) => h.exact) ?? null,
    /** The place a long text names somewhere in it, or null. */
    loose: async (query: string, o: PlaceOptions = {}): Promise<PlaceHit | null> => (await small.loose(query, o).catch(() => null)) ?? big.loose(query, o),
  };
}
export type Places = ReturnType<typeof openPlaces>;

export const fetchPlaces = memoRetry(async (): Promise<Places> => {
  const r = await fetch('/api-data/place-index.json');
  if (!r.ok) throw new Error(`place index answered ${r.status}`);
  return openPlaces((await r.json()) as PlaceIndex);
});
