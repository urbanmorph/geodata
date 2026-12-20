import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { wardKeys } from '../../shared/place-names.mjs';
import { buildTownIndex, buildWardShards, shardFor, townsInQuery, type RawTownWards, type TownIndex } from '../src/town-names';
import { findTownWards, findTownWardsIn, townWardNumberQuery, townWardsHtml, wardByNumber, wardQueries, townWardHref, type WardQuery } from '../src/town-wards';

const wardQuery = (idx: TownIndex, q: string): WardQuery | null => wardQueries(idx, q)[0] ?? null;

// Wards of every town in the home search: a ward by its name ("Chamunda Vihar is ward 12 in Kashipur") or its
// number ("ward 12 panaji"), each opening the ward map framed on the ward.
const RAW = {
  layers: ['sbm_wards', 'wb_amrut_wards'],
  towns: [
    ['Kashipur', 'Uttarakhand', 54, 78.9, 29.15, 79.05, 29.3, [], 0, 's1'],
    ['Panaji', 'Goa', 31, 73.787, 15.45, 73.881, 15.507, [], 0, 's2'],
    ['Malerkotla', 'Punjab', 33, 75.85, 30.5, 75.9, 30.55, [], 0, 's3'],
    ['Sitapur', 'Uttar Pradesh', 30, 80.65, 27.55, 80.7, 27.6, [], 0, 's4'],
    ['Lucknow', 'Uttar Pradesh', 110, 80.83, 26.74, 81.06, 26.93, [], 0, 's5'],
    ['Durgapur', 'West Bengal', 43, 87.25, 23.5, 87.35, 23.58, [], 1, 'w6'],
    ['Nagar', 'Rajasthan', 20, 77.0, 27.4, 77.05, 27.45, [], 0, 's7'],
  ],
};
const WARDS: RawTownWards = {
  towns: {
    s1: [['1', 'Rampura Nijhra', 78.97, 29.217, 78.999, 29.245], ['12', 'Chamunda Vihar', 78.97, 29.2, 78.99, 29.22],
      ['13', 'Indira Nagar', 78.96, 29.2, 78.97, 29.21]],
    s2: [['1', '', 73.799, 15.456, 73.807, 15.464], ['12', '', 73.8, 15.47, 73.81, 15.48]],
    s3: [['14', 'Ravidass Nagar, Gobind Nagar', 75.86, 30.51, 75.87, 30.52]],
    s4: [['3', 'Indira Nagar', 80.66, 27.56, 80.67, 27.57]],
    s5: [['1', 'Hussainganj', 80.9, 26.8, 80.91, 26.81]],
    w6: [['5', '', 87.3, 23.52, 87.31, 23.53]],
  },
};
const index0 = buildTownIndex(RAW as never, { wards_lucknow: { city: 'Lucknow', stateName: 'Uttar Pradesh' } },
  { wards_lucknow: [80.83, 26.74, 81.06, 26.93] }, { wards_lucknow: 110 });
const shards = buildWardShards(WARDS, index0);
const index: TownIndex = { ...index0, shards: Object.keys(shards) };
const find = (q: string) => findTownWardsIn(shards, wardQueries(index, q), index).map((w) => `${w.name} ${w.no} ${w.town}`);

describe('wardKeys', () => {
  it('finds a ward by its whole name, each comma part and each later word that is not a generic one', () => {
    expect(wardKeys('Chamunda Vihar')).toEqual(['chamundavihar']);
    expect(wardKeys('Ravidass Nagar, Gobind Nagar')).toEqual(['ravidasnagar', 'gobindnagar']);
    expect(wardKeys('Sardar Vallab Bhai Patel Ward')).toContain('patelward');
    expect(wardKeys('Khadakpur Devipura Uttari')).toEqual(['khadakpurdevipurautari', 'devipurautari', 'utari']); // doubled letters once
  });
});

describe('buildWardShards', () => {
  it('files each named ward under the first letters of each of its keys', () => {
    expect(Object.keys(shards).sort()).toEqual(['ch', 'go', 'in', 'ni', 'ra']); // "Nijhra" of "Rampura Nijhra"
    expect(shards.ra.map((e) => e[2])).toEqual(['Rampura Nijhra', 'Ravidass Nagar, Gobind Nagar']);
  });
  it('leaves out wards with no name, and towns with their own city ward map', () => {
    expect(Object.values(shards).flat().some((e) => e[0] === 's2' || e[0] === 's5')).toBe(false);
  });
  it('is filed where the query looks', () => {
    for (const [shard, entries] of Object.entries(shards)) {
      for (const e of entries) expect(wardKeys(e[2]).map((k) => shardFor(index, k))).toContain(shard);
    }
  });
  it('splits a big file by the third letter, and a query finds its way to it', () => {
    const many: RawTownWards = { towns: { s1: Array.from({ length: 900 }, (_, i): [string, string, number, number, number, number] =>
      [String(i), `${i % 2 ? 'Mahadev' : 'Manik'} Nagar ${i}`, 78.9, 29.2, 78.91, 29.21]) } };
    const big = buildWardShards(many, index0);
    expect(Object.keys(big).sort()).toEqual(['mah', 'man']);
    expect(Object.values(big).every((e) => JSON.stringify(e).length < 40_000)).toBe(true);
    const idx = { ...index0, shards: Object.keys(big) };
    expect(wardQuery(idx, 'mahadev nagar 5')?.shard).toBe('mah');
    expect(wardQuery(idx, 'manik')?.shard).toBe('man');
  });
});

describe('finding a ward by its name', () => {
  it('answers the ward, its number and its town', () => {
    expect(find('chamunda vihar')).toEqual(['Chamunda Vihar 12 Kashipur']);
    expect(find('Chamunda')).toEqual(['Chamunda Vihar 12 Kashipur']);
  });
  it('finds a ward by a part of its name', () => {
    expect(find('gobind nagar')).toEqual(['Ravidass Nagar, Gobind Nagar 14 Malerkotla']);
  });
  it('lists a name in several towns, and narrows it by a town named', () => {
    expect(find('indira nagar')).toEqual(['Indira Nagar 13 Kashipur', 'Indira Nagar 3 Sitapur']);
    expect(find('indira nagar sitapur')).toEqual(['Indira Nagar 3 Sitapur']);
    expect(find('indira nagar, sitapur, uttar pradesh')).toEqual(['Indira Nagar 3 Sitapur']);
  });
  it('reads the whole query as a ward name when a town in it finds none ("Nagar" is a town)', () => {
    expect(find('gobind nagar')).toEqual(['Ravidass Nagar, Gobind Nagar 14 Malerkotla']);
    expect(find('indira nagar')).toEqual(['Indira Nagar 13 Kashipur', 'Indira Nagar 3 Sitapur']);
  });
  it('needs four letters of a name, and a file to look in', () => {
    expect(wardQueries(index, 'cha')).toEqual([]);
    expect(wardQueries(index, 'zzzz nagar')).toEqual([]);
  });
});

describe('townsInQuery', () => {
  it('takes the town out of the query, the longest name first', () => {
    const r = townsInQuery(index, 'chamunda vihar kashipur');
    expect(r.rest).toEqual(['chamunda', 'vihar']);
    expect(r.towns.map((t) => t.name)).toEqual(['Kashipur']);
  });
  it('leaves a query that is only a town to the town answer', () => {
    expect(townsInQuery(index, 'kashipur').towns).toEqual([]);
    expect(townsInQuery(index, 'kashipur wards').towns).toEqual([]);
  });
});

describe('finding a ward by its number', () => {
  it('reads "ward 12 panaji"', () => {
    const q = townWardNumberQuery(index, 'ward 12 panaji');
    expect(q?.no).toBe('12');
    expect(q?.towns.map((t) => t.id)).toEqual(['s2']);
    expect(townWardNumberQuery(index, 'panaji ward no. 012')?.no).toBe('12');
  });
  it('leaves a town with its own city ward map, and other queries, alone', () => {
    expect(townWardNumberQuery(index, 'ward 12 lucknow')).toBeNull();
    expect(townWardNumberQuery(index, 'panaji 12')).toBeNull();
    expect(townWardNumberQuery(index, 'ward 12 13 panaji')).toBeNull();
  });
  it('answers the ward from the town\'s ward list, framed on it', () => {
    const q = townWardNumberQuery(index, 'ward 12 panaji')!;
    const w = wardByNumber(WARDS.towns.s2, q.towns[0], '12')!;
    expect(townWardHref(w)).toBe('/view/sbm_wards?bbox=73.8,15.47,73.81,15.48');
    expect(townWardsHtml([w])).toContain('<strong>Ward 12</strong>, Panaji');
    expect(wardByNumber(WARDS.towns.s2, q.towns[0], '99')).toBeNull();
  });
  it('names West Bengal\'s map for its towns', () => {
    const q = townWardNumberQuery(index, 'durgapur ward 5')!;
    const w = wardByNumber(WARDS.towns.w6, q.towns[0], '5')!;
    expect(townWardsHtml([w])).toContain('on the West Bengal ward map');
    expect(townWardHref(w)).toContain('/view/wb_amrut_wards?bbox=');
  });
});

describe('townWardsHtml', () => {
  const wq = () => wardQuery(index, 'chamunda vihar')!;
  it('answers one ward with its number, town, state and a View map link', () => {
    const html = townWardsHtml(findTownWards(shards.ch, wq(), index));
    expect(html).toContain('Chamunda Vihar is <strong>ward 12</strong> in Kashipur');
    expect(html).toContain('Uttarakhand, 1 of 54 wards on the all-India ward map');
    expect(html).toContain('href="/view/sbm_wards?bbox=78.97,29.2,78.99,29.22"');
    expect(html).not.toContain('\u2014');
  });
  it('lists several wards, and is empty for none', () => {
    const html = townWardsHtml(findTownWardsIn(shards, wardQueries(index, 'indira nagar'), index));
    expect(html).toContain('Wards matching your search');
    expect(html).toContain('ward 3, Sitapur, Uttar Pradesh');
    expect(townWardsHtml([])).toBe('');
  });
});

describe('the built wards', () => {
  const root = resolve(__dirname, '../..');
  const raw = JSON.parse(readFileSync(resolve(root, 'shared/town_index.json'), 'utf8'));
  const wards = JSON.parse(readFileSync(resolve(root, 'shared/town_wards.json'), 'utf8'));
  const built = buildTownIndex(raw, {}, {}, {});
  const all = buildWardShards(wards, built);
  const idx = { ...built, shards: Object.keys(all) };
  it('finds Kashipur\'s Chamunda Vihar by name', () => {
    const wq = wardQuery(idx, 'chamunda vihar kashipur')!;
    expect(findTownWards(all[wq.shard], wq, idx).map((w) => `${w.name}, ${w.town}`)).toContain('Chamunda Vihar, Kashipur');
  });
  it('has Panaji\'s wards by number (31 rows, one a repeat), framed in Goa', () => {
    const id = raw.towns.find((t: unknown[]) => t[0] === 'Panaji')[9];
    const p = wards.towns[id];
    expect(p).toHaveLength(30);
    expect(p.find((w: unknown[]) => w[0] === '12')).toBeTruthy();
    expect(p.every((w: unknown[]) => (w[2] as number) > 73.7 && (w[4] as number) < 74)).toBe(true);
  });
  it('keeps every shard small enough for a keystroke', () => {
    const biggest = Math.max(...Object.values(all).map((e) => JSON.stringify(e).length));
    expect(biggest).toBeLessThan(100_000);
  });
});

// A search written as an address (owner, 2026-12-20): "Sri Krishna Nagar, Maharani pet, visakhapatnam" found
// nothing, though Krishna Nagar is ward 29 of Visakhapatnam. Commas part the places an address lists, and the
// data decides which of its words make a name: no list of words to drop.
describe('a search written as an address', () => {
  it('reads each comma part in turn, the first first, in the town another part names', () => {
    expect(find('Sri Chamunda Vihar, Maharani pet, Kashipur')).toEqual(['Chamunda Vihar 12 Kashipur']);
    expect(find('Maharani pet, Indira Nagar, Sitapur')).toEqual(['Indira Nagar 3 Sitapur']);
  });
  it('finds the words of a part that are a whole name ("Sri" of "Sri Chamunda Vihar" is none)', () => {
    expect(find('sri chamunda vihar kashipur')).toEqual(['Chamunda Vihar 12 Kashipur']);
    expect(find('near rampura nijhra, kashipur')).toEqual(['Rampura Nijhra 1 Kashipur']);
  });
  it('takes some of the words only as a whole name, never as the start of one', () => {
    expect(find('chamunda kashipur')).toEqual(['Chamunda Vihar 12 Kashipur']); // all of it: the start of a name, as before
    expect(find('sri chamunda kashipur')).toEqual([]); // some of it: "Chamunda" is no name
    expect(find('near nijhra kashipur')).toEqual([]); // nor a later word of one ("Nijhra" of "Rampura Nijhra")
  });
  it('tries some of the words only in a town the search names (logged: "west bengal" found a locality "West")', () => {
    expect(find('sri chamunda vihar')).toEqual([]);
  });
  it('with no town named, reads only the first part, the place (logged: "padumpur-ii, west" found "West ...")', () => {
    expect(find('chamunda vihar, rampura')).toEqual(['Chamunda Vihar 12 Kashipur']);
    expect(find('maharani pet, rampura')).toEqual([]);
  });
  it('still finds a name with a comma in it, written as it is', () => {
    expect(find('ravidass nagar, gobind nagar')).toEqual(['Ravidass Nagar, Gobind Nagar 14 Malerkotla']);
  });
  it('puts the first part that names something first', () => {
    const qs = wardQueries(index, 'sri chamunda vihar, indira nagar, kashipur').map((q) => q.q);
    expect(qs.indexOf('chamundavihar')).toBeLessThan(qs.indexOf('indiranagar'));
  });
});
