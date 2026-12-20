import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { resolve } from 'node:path';
import { buildTownIndex, buildWardShards, type RawTownLocalities, type RawTownWards, type TownIndex } from '../src/town-names';
import { findTownWardsIn, townWardHref, townWardItemHtml, townWardsHtml, wardQueries } from '../src/town-wards';

// Localities in the home search: names only (a colony, a para, a neighbourhood), each answering the town and
// ward it lies in and opening the ward map we publish there, framed on it. None is a map of its own.
const RAW = {
  layers: ['sbm_wards', 'wb_amrut_wards'],
  towns: [
    ['Kashipur', 'Uttarakhand', 54, 78.9, 29.15, 79.05, 29.3, [], 0, 's1'],
    ['Lucknow', 'Uttar Pradesh', 110, 80.83, 26.74, 81.06, 26.93, [], 0, 's5'],
  ],
};
const WARDS: RawTownWards = {
  towns: { s1: [['13', 'Indira Nagar', 78.96, 29.2, 78.97, 29.21], ['9', 'Garhi Anshik Aminabad', 78.95, 29.2, 78.96, 29.21]] },
};
const LOCALITIES: RawTownLocalities = {
  towns: {
    s1: [['Shiv Colony', '12', 's', 78.97, 29.2, 78.98, 29.21], ['Indira Nagar Extension', '13', 'o', 78.96, 29.2, 78.97, 29.21],
      ['Pakka Kot', '', 'o', 78.95, 29.19, 78.96, 29.2]],
    s5: [['Aminabad', '7', 's', 80.92, 26.84, 80.93, 26.85, { wards_lucknow: '30' }],
      ['Shiv Colony', '40', 'o', 80.95, 26.86, 80.96, 26.87]],
    'c-wards_kolkata': [['Salt Lake', '', 'o', 88.39, 22.57, 88.41, 22.59, { wards_kolkata: '32' }]],
    'c-wards_lucknow_old': [['Hazratganj', '', 's', 80.94, 26.84, 80.95, 26.85, { wards_lucknow_old: '12' }]],
  },
};
const PLACES = {
  wards_lucknow: { city: 'Lucknow', stateName: 'Uttar Pradesh' }, wards_lucknow_old: { city: 'Lucknow', stateName: 'Uttar Pradesh' },
  wards_kolkata: { city: 'Kolkata', stateName: 'West Bengal' },
};
const BBOXES: Record<string, [number, number, number, number]> = {
  wards_lucknow: [80.83, 26.74, 81.06, 26.93], wards_lucknow_old: [80.83, 26.74, 81.06, 26.93], wards_kolkata: [88.2, 22.4, 88.5, 22.7],
};
const index0 = buildTownIndex(RAW as never, PLACES, BBOXES, { wards_lucknow: 110, wards_kolkata: 144 });
const shards = buildWardShards(WARDS, index0, LOCALITIES);
const index: TownIndex = { ...index0, shards: Object.keys(shards) };
const hits = (q: string) => findTownWardsIn(shards, wardQueries(index, q), index);
const find = (q: string) => hits(q).map((w) => `${w.name} ${w.no} ${w.town}`);

describe('buildWardShards with localities', () => {
  it('files localities with their source, in towns with a city ward map too', () => {
    expect(shards.sh.map((e) => [e[0], e[2], e[7]])).toEqual([['s1', 'Shiv Colony', 's'], ['s5', 'Shiv Colony', 'o']]);
    expect(shards.am.map((e) => e[0])).toEqual(['s1', 's5']);
    expect(shards.am[1][8]).toEqual({ wards_lucknow: '30' });
  });
  it('leaves a ward entry as it was', () => {
    expect(shards.in.find((e) => e[2] === 'Indira Nagar')).toEqual(['s1', '13', 'Indira Nagar', 78.96, 29.2, 78.97, 29.21]);
  });
});

describe('finding a locality', () => {
  it('answers the locality, its ward and its town', () => {
    expect(find('shiv colony kashipur')).toEqual(['Shiv Colony 12 Kashipur']);
  });
  it('narrows by a town that has its own city ward map', () => {
    expect(find('shiv colony lucknow')).toEqual(['Shiv Colony  Lucknow']);
    expect(find('aminabad')[0]).toBe('Aminabad 30 Lucknow');
  });
  it('puts a whole name before one a later word of which matches', () => {
    expect(find('aminabad')).toEqual(['Aminabad 30 Lucknow', 'Garhi Anshik Aminabad 9 Kashipur']);
  });
  it('puts a ward before a locality that matches as well', () => {
    expect(find('indira nagar')).toEqual(['Indira Nagar 13 Kashipur', 'Indira Nagar Extension 13 Kashipur']);
  });
});

describe('a city with only its city ward map', () => {
  it('is a town, opening its map', () => {
    const t = index.towns.find((x) => x[10] === 'c-wards_kolkata')!;
    expect([t[0], t[1], t[8], t[9]]).toEqual(['Kolkata', 'West Bengal', 'wards_kolkata', 'wards_kolkata']);
    expect(index.cities.wards_kolkata).toEqual([144, 'Kolkata']);
  });
  it('is not made twice for a city another of its maps already opens', () => {
    expect(index.towns.some((x) => x[10] === 'c-wards_lucknow_old')).toBe(false);
  });
  it('answers its localities, with its map\'s ward number', () => {
    const [w] = hits('salt lake');
    expect(townWardHref(w)).toBe('/view/wards_kolkata?bbox=88.39,22.57,88.41,22.59');
    expect(townWardsHtml([w])).toContain('Salt Lake is in <strong>ward 32</strong> of Kolkata');
  });
  it('gives a locality of a city\'s other map to the town that opens the city', () => {
    const [w] = hits('hazratganj');
    expect([w.town, w.no, townWardHref(w)]).toEqual(['Lucknow', '', '/view/wards_lucknow?bbox=80.94,26.84,80.95,26.85']);
  });
});

describe('a locality answer', () => {
  it('says the ward on the map it opens, framed on the locality', () => {
    const [w] = hits('shiv colony kashipur');
    expect(townWardHref(w)).toBe('/view/sbm_wards?bbox=78.97,29.2,78.98,29.21');
    const html = townWardsHtml([w]);
    expect(html).toContain('Shiv Colony is in <strong>ward 12</strong> of Kashipur');
    expect(html).toContain('Uttarakhand, on the all-India ward map');
    expect(html).not.toContain('OpenStreetMap');
  });
  it('opens a town\'s own city ward map, with the ward number that map shows', () => {
    const [w] = hits('aminabad');
    expect(townWardHref(w)).toBe('/view/wards_lucknow?bbox=80.92,26.84,80.93,26.85');
    const html = townWardsHtml([w]);
    expect(html).toContain('Aminabad is in <strong>ward 30</strong> of Lucknow');
    expect(html).toContain('Uttar Pradesh, on the Lucknow ward map');
  });
  it('says no ward number when the city map does not hold it (never the all-India map\'s)', () => {
    expect(townWardsHtml(hits('shiv colony lucknow'))).toContain('Shiv Colony is in <strong>Lucknow</strong>');
  });
  it('credits OpenStreetMap for its names', () => {
    const [w] = hits('pakka kot');
    expect(townWardsHtml([w])).toContain('Name from OpenStreetMap');
    expect(townWardItemHtml(w)).toContain('Kashipur, Uttarakhand, name from OpenStreetMap');
  });
  it('lists a locality among wards with its ward and town', () => {
    const html = townWardsHtml(hits('indira nagar'));
    expect(html).toContain('Places matching your search');
    expect(html).toContain('ward 13, Kashipur, Uttarakhand, name from OpenStreetMap');
    expect(html).not.toContain('\u2014');
  });
});

describe('the built localities', () => {
  const root = resolve(__dirname, '../..');
  const raw = JSON.parse(readFileSync(resolve(root, 'shared/town_index.json'), 'utf8'));
  const wards = JSON.parse(readFileSync(resolve(root, 'shared/town_wards.json'), 'utf8'));
  const locs = JSON.parse(readFileSync(resolve(root, 'shared/town_localities.json'), 'utf8'));
  const built = buildTownIndex(raw, { wards_vizag: { city: 'Visakhapatnam', stateName: 'Andhra Pradesh' } },
    { wards_vizag: [83.0, 17.6, 83.5, 18.0] }, {});
  const all = buildWardShards(wards, built, locs);
  const idx = { ...built, shards: Object.keys(all) };
  it('finds Krishna Nagar in Visakhapatnam, on the Vizag ward map', () => {
    const [w] = findTownWardsIn(all, wardQueries(idx, 'krishna nagar visakhapatnam'), idx);
    expect(`${w.name}, ${w.town}`).toBe('Krishna Nagar, Visakhapatnam');
    expect(townWardHref(w)).toMatch(/^\/view\/wards_vizag\?bbox=8[23]\./);
  });
  it('keeps every shard small enough for a keystroke (as sent, compressed)', () => {
    const biggest = Math.max(...Object.values(all).map((e) => gzipSync(JSON.stringify(e)).length));
    expect(biggest).toBeLessThan(40_000);
  });
});
