import { describe, it, expect } from 'vitest';
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { WARD_BBOXES } from '../functions/lib/ward-bboxes';
import { WARD_PLACES } from '../functions/lib/ward-places';

// Every ward map is in the search, by default: this fails when a ward layer is added or re-baked and the search
// files were not built again, and says what to run. Two kinds of ward map:
//   - a city ward map (wards_<city>): its city (ward-places.ts), its extent (ward-bboxes.ts, which also lets
//     locate find it) and its ward list (public/ward-index/<id>.json, the ward answers);
//   - a ward map of many towns (sbm_wards, wb_amrut_wards): its towns and wards, read from the published
//     parquet by scripts/build_town_index.py into shared/town_index.json and shared/town_wards.json, and the
//     localities inside their wards into shared/town_localities.json (placed in every ward map, city maps too).
const ROOT = resolve(__dirname, '../..');
const catalog = JSON.parse(readFileSync(resolve(ROOT, 'catalog.json'), 'utf8'));
const townIndex = JSON.parse(readFileSync(resolve(ROOT, 'shared/town_index.json'), 'utf8'));
const townWards = JSON.parse(readFileSync(resolve(ROOT, 'shared/town_wards.json'), 'utf8'));
const townLocalities = JSON.parse(readFileSync(resolve(ROOT, 'shared/town_localities.json'), 'utf8'));

// Layers under the city-wards theme that are not ward maps a ward is looked up in, each with why.
const NOT_WARD_MAPS: Record<string, string> = {
  corporation_bengaluru: 'the five corporations of Greater Bengaluru, not wards',
  bda_jurisdiction: 'a planning authority boundary',
  bda_layouts: 'planned layouts, not wards',
  zones_bengaluru_gba: 'zones, each of many wards',
  zones_pune: 'zones, each of many wards',
  zones_chennai: 'zones, each of many wards',
};
const CITY_FIX = (id: string) =>
  `${id} is a city ward map: add it to web/functions/lib/ward-places.ts, then run ` +
  '`node web/scripts/gen-ward-bboxes.mjs`, `python3 scripts/build_ward_index.py ' + id + '` and ' +
  '`python3 scripts/build_town_index.py` (its localities)';
const TOWNS_FIX = (id: string) =>
  `${id} holds many towns: add it to MULTI_TOWN in scripts/build_town_index.py (and read its town and ward ` +
  'columns there), then run `python3 scripts/build_town_index.py --refresh`';

const wardLayers = catalog.layers.filter((l: { category?: string; id: string }) => l.category === 'city-wards'
  || l.id.startsWith('wards_'));

describe('every ward map is in the search', () => {
  it('knows what each ward layer is', () => {
    const unknown = wardLayers.map((l: { id: string }) => l.id)
      .filter((id: string) => !id.startsWith('wards_') && !(id in townIndex.sources) && !(id in NOT_WARD_MAPS));
    expect(unknown, unknown.map((id: string) => `${id} is a new ward layer, not yet in the search. One city's ` +
      'wards: name it wards_<city> and this test says what to run. Many towns: ' + TOWNS_FIX(id) +
      '. Not a ward map: add it to NOT_WARD_MAPS in this test with why.').join('\n')).toEqual([]);
  });

  for (const l of wardLayers.filter((x: { id: string }) => x.id.startsWith('wards_'))) {
    it(`${l.id}: its city, extent and ward list are there`, () => {
      expect(WARD_PLACES[l.id as keyof typeof WARD_PLACES], CITY_FIX(l.id)).toBeTruthy();
      expect(WARD_BBOXES[l.id], CITY_FIX(l.id)).toBeTruthy();
      expect(existsSync(resolve(ROOT, 'web/public/ward-index', `${l.id}.json`)), CITY_FIX(l.id)).toBe(true);
    });
  }

  for (const [id, src] of Object.entries(townIndex.sources as Record<string, { url: string; rows: number }>)) {
    it(`${id}: its towns and wards were built from the layer now published`, () => {
      const layer = catalog.layers.find((l: { id: string }) => l.id === id);
      expect(layer, `${id} is in shared/town_index.json but not in catalog.json: ${TOWNS_FIX(id)}`).toBeTruthy();
      expect({ url: layer.parquet.url, rows: layer.rows }, `${id} changed since the search was built: run ` +
        '`python3 scripts/build_town_index.py --refresh`').toEqual(src);
    });
  }

  it('has the wards of the towns it has, and the towns of the wards', () => {
    const ids = new Set(townIndex.towns.map((t: unknown[]) => t[9]));
    const orphans = Object.keys(townWards.towns).filter((id) => !ids.has(id));
    expect(orphans, 'shared/town_wards.json is out of step with town_index.json: run `python3 scripts/build_town_index.py`').toEqual([]);
  });

  it('has the localities of the towns it has, placed in every ward map now published', () => {
    // Every ward map places localities (a city map gives the ward number it shows), so a ward map added or
    // re-baked means building them again: that is how a new map gets its localities.
    const fix = 'a ward map changed since the localities were placed: run `python3 scripts/build_town_index.py`';
    const maps = catalog.layers.filter((l: { id: string }) => l.id.startsWith('wards_') || l.id in townIndex.sources);
    expect(townLocalities.wards_from, fix).toEqual(Object.fromEntries(maps.map((l: { id: string; rows: number; parquet: { url: string } }) =>
      [l.id, { url: l.parquet.url, rows: l.rows }])));
    const ids = new Set(townIndex.towns.map((t: unknown[]) => t[9]));
    const orphans = Object.keys(townLocalities.towns)
      .filter((id) => !ids.has(id) && !(id.startsWith('c-') && id.slice(2) in WARD_PLACES));
    expect(orphans, 'shared/town_localities.json is out of step with town_index.json: run `python3 scripts/build_town_index.py`').toEqual([]);
  });
});
