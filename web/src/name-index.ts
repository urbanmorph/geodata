// Finds a place by its name or code in a layer's name index: one file per layer, sorted by search key and cut
// into small gzipped blocks (scripts/bake_name_index.py says how). A search reads the directory once, then the
// block or two its key falls in, by range request, so it costs the same for 24 wards and 50 lakh places.
// Pure but for the fetch it is handed; map-search.ts owns the box.
import { nameKey, placeKey, placeWords } from '../../shared/place-names.mjs';

/** web/public/api-data/name-index/<id>.json */
export type NameIndex = {
  version: number; url: string; bytes: number; dir: [number, number]; places: number;
  search: { name: string | string[]; also?: (string | string[])[]; context?: (string | string[])[]; label?: string; pieces?: boolean };
};
/** [key, kind, name, context, x, y] or [..., w, s, e, n], then the other name or code it was found by. In a file
 *  made of many layers (place-search.ts) the kind is 10 times the layer's position plus the usual 0, 1 or 2. */
type Row = [string, number, string, string, ...(number | string)[]];
export type Place = {
  name: string; context: string; bbox: [number, number, number, number]; via: string;
  /** The position of the layer it is from, in a file made of many. */
  tier?: number;
  /** The search is this place's whole name (or code), not the start or a later word of it. */
  exact?: boolean;
};
export type SearchOptions = { accept?: (p: Place) => boolean; max?: number };
export type ReadRange = (url: string, start: number, end: number) => Promise<ArrayBuffer>;

const MAX_HITS = 8;
const MIN_KEY = 2;
/** Blocks read for one reading of a search, and for a name with where it is typed after it: a common name
 *  ("talab") fills many, and the one asked for may be in the last. Read a few at a time. */
const MAX_BLOCKS = 6;
const MAX_BLOCKS_NEAR = 48;
const AT_ONCE = 8;
const MAX_READINGS = 6;
const MAX_LOOSE = 18;

const gunzip = async <T>(data: ArrayBuffer): Promise<T> =>
  new Response(new Blob([data]).stream().pipeThrough(new DecompressionStream('gzip'))).json() as Promise<T>;

/** Bytes start to end (not included) of a file; a server that sends the whole file is cut to size. */
export const readRange: ReadRange = async (url, start, end) => {
  const r = await fetch(url, { headers: { range: `bytes=${start}-${end - 1}` } });
  if (!r.ok) throw new Error(`name index answered ${r.status}`);
  const b = await r.arrayBuffer();
  return r.status === 206 ? b : b.slice(start, end);
};

type Reading = { key: string; near: string[] };

/** What a search can mean, in the order to try: all of it as one name; its first comma part, near what the other
 *  parts say; then its first words as the name and the rest as where it is ("rampur bareilly"), the longest name
 *  first, and the other way round. The index decides which of them names a place. */
export function readings(query: string): Reading[] {
  const out: Reading[] = [];
  const add = (name: string[], near: string[]) => {
    for (const key of new Set([nameKey(name.join(' ')), placeKey(name)])) {
      if (key.length < MIN_KEY && !/^\d$/.test(key)) continue;
      const r = { key, near: near.map(nameKey).filter(Boolean) };
      if (!out.some((x) => x.key === r.key && x.near.join() === r.near.join())) out.push(r);
    }
  };
  const parts = query.split(',').map(placeWords).filter((p) => p.length);
  const ws = parts.flat();
  add(ws, []);
  if (parts.length > 1) add(parts[0], parts.slice(1).flat());
  for (let n = ws.length - 1; n >= 1; n--) {
    add(ws.slice(0, n), ws.slice(n));
    add(ws.slice(-n), ws.slice(0, -n));
  }
  return out.slice(0, MAX_READINGS);
}

const nearby = (r: Row, near: string[]): boolean => {
  if (!near.length) return true;
  const where = [r[2], r[3]].flatMap((t) => placeWords(t).map(nameKey));
  const all = where.join('');
  return near.every((w) => where.some((x) => x.startsWith(w)) || (w.length >= 5 && all.includes(w)));
};

/** A whole name first, then a code or other name, then a later word, then what only starts with the search; the
 *  layer listed first wins between equals. */
const rank = (r: Row, key: string): number => (r[0] === key ? [0, 200, 100] : [300, 500, 400])[r[1] % 10] + Math.floor(r[1] / 10);

/** What a long search can mean when no reading of it holds: each word and pair of words as a place's whole
 *  name, the pairs first, with every other word as a hint of where it is. */
function looseReadings(query: string): Reading[] {
  const ws = placeWords(query);
  const out: Reading[] = [];
  for (let n = Math.min(2, ws.length - 1); n >= 1; n--) {
    for (let i = 0; i + n <= ws.length; i++) {
      const key = placeKey(ws.slice(i, i + n));
      if (key.length >= 4 && !out.some((x) => x.key === key)) out.push({ key, near: [...ws.slice(0, i), ...ws.slice(i + n)].map(nameKey) });
    }
  }
  return out.slice(0, MAX_LOOSE);
}

function toPlace(r: Row, key: string): Place {
  const rest = r.slice(4);
  const nums = rest.filter((v): v is number => typeof v === 'number');
  const via = rest.find((v): v is string => typeof v === 'string') ?? '';
  const [w, s, e = w, n = s] = nums;
  return { name: r[2], context: r[3], bbox: [w, s, e, n], via, tier: Math.floor(r[1] / 10), exact: r[0] === key && r[1] % 10 !== 1 };
}

export function openNameIndex(index: NameIndex, read: ReadRange = readRange) {
  type Dir = { keys: string[]; starts: number[] };
  let dir: Promise<Dir> | null = null;
  const blocks = new Map<number, Promise<Row[]>>();
  const directory = (): Promise<Dir> => (dir ??= read(index.url, ...index.dir)
    .then((b) => gunzip<{ keys: string[]; sizes: number[] }>(b))
    .then(({ keys, sizes }) => {
      const starts = [0];
      for (const n of sizes) starts.push(starts[starts.length - 1] + n);
      return { keys, starts };
    })
    .catch((e) => { dir = null; throw e; }));
  const block = (d: Dir, i: number): Promise<Row[]> => {
    let p = blocks.get(i);
    if (!p) {
      p = read(index.url, d.starts[i], d.starts[i + 1]).then((b) => gunzip<Row[]>(b));
      p.catch(() => blocks.delete(i)); // a failed read is tried again next time
      blocks.set(i, p);
    }
    return p;
  };

  async function find({ key, near }: Reading, accept: (r: Row) => boolean): Promise<Row[]> {
    const d = await directory();
    // the last block that starts before the key: its end may hold the key's first entries
    let lo = 0;
    let hi = d.keys.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (d.keys[mid] < key) lo = mid + 1; else hi = mid;
    }
    const got: Row[] = [];
    const from = Math.max(lo - 1, 0);
    let to = from;
    while (to < d.keys.length && to - from < (near.length ? MAX_BLOCKS_NEAR : MAX_BLOCKS)
      && (d.keys[to] <= key || (d.keys[to].startsWith(key) && to - from < MAX_BLOCKS))) to++;
    const step = near.length ? AT_ONCE : 1;
    for (let i = from; i < to; i += step) {
      const read = await Promise.all(Array.from({ length: Math.min(step, to - i) }, (_, k) => block(d, i + k)));
      for (const r of read.flat()) if (r[0].startsWith(key) && accept(r)) got.push(r);
      if (got.length >= MAX_HITS && (near.length || got.some((r) => r[0] !== key))) break; // past every whole match
    }
    return got;
  }

  return {
    /** Reads the directory ahead of the first search. */
    warm: () => void directory().catch(() => {}),
    async search(query: string, { accept, max = MAX_HITS }: SearchOptions = {}): Promise<Place[]> {
      for (const reading of readings(query)) {
        const { key, near } = reading;
        const rows = await find(reading, (r) => nearby(r, near) && (!accept || accept(toPlace(r, key))));
        if (!rows.length) continue;
        const seen = new Set<string>();
        const out: Place[] = [];
        for (const r of rows.sort((a, b) => rank(a, key) - rank(b, key))) {
          const id = JSON.stringify(r.slice(2, 6));
          if (seen.has(id)) continue;
          seen.add(id);
          out.push(toPlace(r, key));
          if (out.length === max) break;
        }
        return out;
      }
      return [];
    },
    /** The place a long text names somewhere in it ("village bandakpur, tehsil damoh"): a whole name whose district
     *  or state at least two of the other words also say. Null when nothing agrees. */
    async searchLoose(query: string, { accept }: SearchOptions = {}): Promise<Place | null> {
      let best: { r: Row; key: string; hits: number } | null = null;
      const tried = await Promise.all(looseReadings(query).map(async (reading) => {
        const hitsOf = (r: Row): number => {
          const where = placeWords(r[3]).map(nameKey);
          return reading.near.filter((w) => w.length >= 3 && where.includes(w)).length;
        };
        const rows = await find(reading, (r) => r[0] === reading.key && r[1] % 10 !== 1 && hitsOf(r) >= 2 && (!accept || accept(toPlace(r, reading.key))));
        return { reading, rows: rows.map((r) => ({ r, hits: hitsOf(r) })) };
      }));
      for (const { reading, rows } of tried) {
        for (const { r, hits } of rows) {
          if (!best || hits > best.hits || (hits === best.hits && best.key === reading.key && r[1] < best.r[1])) best = { r, key: reading.key, hits };
        }
      }
      return best && toPlace(best.r, best.key);
    },
  };
}
