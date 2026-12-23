// The two place files (place-search.ts) made small, for tests: rows of [layer, name, context, box, other name?].
import { gzipSync } from 'node:zlib';
import { nameKey, placeWords } from '../../../shared/place-names.mjs';
import { openPlaces, type PlaceIndex, type Tier } from '../../src/place-search';

export type Spot = [string, string, string, [number, number, number, number], string?];
const BIG: Tier[] = [['lgd_states', 'State', true], ['lgd_districts', 'District', true], ['sbm_wards', 'Town', true],
  ['lgd_subdistricts', 'Taluka or tehsil', true], ['wris_rivers', 'River', false]].map(([layer, label, place]) => ({ layer, label, place } as Tier));
const SMALL: Tier[] = [['lgd_villages', 'Village', true], ['ir_stations', 'Railway station', false]].map(([layer, label, place]) => ({ layer, label, place } as Tier));

export function placesOf(spots: Spot[]) {
  const files: Record<string, Buffer> = {};
  const reads: string[] = [];
  const file = (name: string, tiers: Tier[]) => {
    const rows = spots.flatMap(([layer, n, context, box, via]) => {
      const t = tiers.findIndex((x) => x.layer === layer) * 10;
      if (t < 0) return [];
      const later = placeWords(n).slice(1).map((_, i, a) => [nameKey(a.slice(i).join(' ')), t + 1, n, context, ...box]);
      return [[nameKey(n), t, n, context, ...box], ...later, ...(via ? [[nameKey(via), t + 2, n, context, ...box, via]] : [])];
    }).sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : Number(a[1]) - Number(b[1])));
    const block = gzipSync(JSON.stringify(rows));
    const dir = gzipSync(JSON.stringify({ keys: rows.length ? [rows[0][0]] : [], sizes: rows.length ? [block.length] : [] }));
    files[name] = Buffer.concat([block, dir]);
    return { url: name, bytes: files[name].length, dir: [block.length, files[name].length] as [number, number], places: rows.length, tiers };
  };
  const index: PlaceIndex = { version: 1, big: file('big', BIG), small: file('small', SMALL) };
  return { reads, places: openPlaces(index, async (u, s, e) => { reads.push(u); return new Uint8Array(files[u].subarray(s, e)).buffer as ArrayBuffer; }) };
}
