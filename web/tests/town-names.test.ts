import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { buildTownIndex, findTowns, townsHtml, townHref, type TownIndex } from '../src/town-names';

// Towns of the all-India ward map in the home search: "Panaji" answers "Panaji, Goa: 31 wards" with a link that
// opens the map on the town; a town with its own city ward map links that map instead.
const RAW = {
  layers: ['sbm_wards', 'wb_amrut_wards'],
  towns: [
    ['Aurangabad', 'Bihar', 23, 84.35, 24.73, 84.4, 24.78, [], 0, 's801300'],
    ['Aurangabad', 'Maharashtra', 115, 75.25, 19.8, 75.42, 19.95, [], 0, 's802765'],
    ['Bruhat Bengaluru', 'Karnataka', 198, 77.46, 12.83, 77.78, 13.14, [], 0, 's803162'],
    ['Kurduvadi', 'Maharashtra', 17, 75.4, 18.07, 75.45, 18.11, ['Kurduwadi'], 0, 's802800'],
    ['Panaji', 'Goa', 31, 73.787, 15.45, 73.881, 15.507, [], 0, 's803243'],
    ['Pernem', 'Goa', 10, 73.76, 15.686, 73.813, 15.734, [], 0, 's803240'],
    ['Lucknow', 'Uttar Pradesh', 110, 80.83, 26.74, 81.06, 26.93, [], 0, 's800994'],
    ['Navi Mumbai', 'Maharashtra', 111, 72.98, 18.98, 73.1, 19.2, [], 0, 's802794'],
    ['Mysore', 'Karnataka', 65, 76.58, 12.24, 76.72, 12.38, [], 0, 's803211'],
    ['Durgapur', 'West Bengal', 43, 87.25, 23.5, 87.35, 23.58, [], 1, 'w250034'],
  ],
} as const;
const PLACES = {
  wards_lucknow: { city: 'Lucknow', stateName: 'Uttar Pradesh' },
  wards_bengaluru_gba: { city: 'Bengaluru', stateName: 'Karnataka' },
  wards_bengaluru_bbmp_2022: { city: 'Bengaluru', stateName: 'Karnataka' },
  wards_navi_mumbai: { city: 'Navi Mumbai', stateName: 'Maharashtra' },
  wards_mumbai: { city: 'Mumbai', stateName: 'Maharashtra' },
  wards_mysuru: { city: 'Mysuru', stateName: 'Karnataka' },
};
const BBOXES = {
  wards_lucknow: [80.83, 26.74, 81.06, 26.93],
  wards_bengaluru_gba: [77.45, 12.83, 77.79, 13.15],
  wards_bengaluru_bbmp_2022: [77.45, 12.83, 77.79, 13.15],
  wards_navi_mumbai: [72.97, 18.97, 73.11, 19.21],
  wards_mumbai: [72.77, 18.89, 72.99, 19.27],
  wards_mysuru: [76.57, 12.23, 76.73, 12.39],
} as Record<string, [number, number, number, number]>;
const ROWS = { wards_mysuru: 65, wards_lucknow: 110, wards_bengaluru_gba: 369, wards_bengaluru_bbmp_2022: 243, wards_navi_mumbai: 111, wards_mumbai: 227 };
const index: TownIndex = buildTownIndex(RAW as never, PLACES, BBOXES, ROWS);
const names = (q: string) => findTowns(index, q).map((h) => `${h.name}, ${h.state}`);

describe('buildTownIndex', () => {
  it('points a town with its own city ward map at that map, the city\'s current one first', () => {
    const city = (n: string) => index.towns.find((t) => t[0] === n)?.[8];
    expect(city('Lucknow')).toBe('wards_lucknow');
    expect(city('Bruhat Bengaluru')).toBe('wards_bengaluru_gba');
    expect(city('Navi Mumbai')).toBe('wards_navi_mumbai'); // not Mumbai's map: its centre is outside it
    expect(city('Panaji')).toBe('');
    expect(index.towns.find((t) => t[0] === 'Durgapur')?.slice(9)).toEqual(['wb_amrut_wards', 'w250034']);
    expect(city('Mysore')).toBe('wards_mysuru'); // an older name of the city
    expect(index.cities).toEqual({ wards_lucknow: [110, 'Lucknow'], wards_bengaluru_gba: [369, 'Bengaluru'],
      wards_navi_mumbai: [111, 'Navi Mumbai'], wards_mysuru: [65, 'Mysuru'], wards_mumbai: [227, 'Mumbai'] });
  });

  it('makes a town of a city whose map no town opens, once, and knows each map\'s town', () => {
    expect(index.towns.filter((t) => t[0] === 'Mumbai').map((t) => t.slice(8))).toEqual([['wards_mumbai', 'wards_mumbai', 'c-wards_mumbai']]);
    expect(index.cityTowns?.wards_mumbai).toBe('c-wards_mumbai');
    expect(index.cityTowns?.wards_bengaluru_bbmp_2022).toBe(index.cityTowns?.wards_bengaluru_gba);
    expect(names('mumbai')[0]).toBe('Mumbai, Maharashtra');
  });

  it('needs the state to agree as well as the place', () => {
    const idx = buildTownIndex({ layers: ['sbm_wards'], towns: [['Lucknow', 'Bihar', 5, 80.9, 26.8, 80.95, 26.85, [], 0, 'x']] } as never,
      PLACES, BBOXES, ROWS);
    expect(idx.towns[0][8]).toBe('');
  });
});

describe('findTowns', () => {
  it('finds Panaji by its name, and by Panjim', () => {
    expect(names('panaji')).toEqual(['Panaji, Goa']);
    expect(names('Panjim')).toEqual(['Panaji, Goa']);
    expect(names('panaji wards')).toEqual(['Panaji, Goa']);
    expect(names('ward map of panaji goa')).toEqual(['Panaji, Goa']);
  });

  it('marks a whole name as exact and a start of one as not', () => {
    expect(findTowns(index, 'panaji')[0].exact).toBe(true);
    expect(findTowns(index, 'pana')[0].exact).toBe(false);
  });

  it('finds a town by its older or newer name', () => {
    expect(names('mysuru')).toEqual(['Mysore, Karnataka']);
    expect(names('mysore')).toEqual(['Mysore, Karnataka']);
  });

  it('finds a town by another spelling its wards carry', () => {
    expect(names('kurduwadi')).toEqual(['Kurduvadi, Maharashtra']);
  });

  it('finds a town by a later word of its name', () => {
    expect(names('bengaluru')).toEqual(['Bruhat Bengaluru, Karnataka']);
  });

  it('lists towns of one name in every state, the biggest first, and narrows them by a state named', () => {
    expect(names('aurangabad')).toEqual(['Aurangabad, Maharashtra', 'Aurangabad, Bihar']);
    expect(names('aurangabad bihar')).toEqual(['Aurangabad, Bihar']);
  });

  it('answers nothing for a short or unknown query', () => {
    expect(names('goa')).toEqual([]);
    expect(names('pan')).toEqual([]);
    expect(names('xyzzy town')).toEqual([]);
    expect(names('')).toEqual([]);
  });

  it('gives at most three towns', () => {
    const many = buildTownIndex({ layers: ['sbm_wards'], towns: ['Bihar', 'Assam', 'Goa', 'Kerala'].map((s, i) =>
      ['Rampur', s, 10 + i, 80, 20, 80.1, 20.1, [], 0, `r${i}`]) } as never, {}, {}, {});
    expect(findTowns(many, 'rampur')).toHaveLength(3);
  });
});

describe('townHref', () => {
  it('opens the all-India ward map framed on the town', () => {
    const [h] = findTowns(index, 'panaji');
    expect(townHref(h)).toBe('/view/sbm_wards?bbox=73.787,15.45,73.881,15.507');
  });
  it('opens the city ward map when the town has one', () => {
    const [h] = findTowns(index, 'lucknow');
    expect(townHref(h)).toBe('/view/wards_lucknow');
  });
});

describe('townsHtml', () => {
  it('answers one town with its ward count and a View map link', () => {
    const html = townsHtml(findTowns(index, 'panaji'));
    expect(html).toContain('Panaji, Goa: <strong>31 wards</strong>');
    expect(html).toContain('On the all-India ward map');
    expect(townsHtml(findTowns(index, 'durgapur'))).toContain('On the West Bengal ward map');
    expect(townHref(findTowns(index, 'durgapur')[0])).toBe('/view/wb_amrut_wards?bbox=87.25,23.5,87.35,23.58');
    expect(html).toContain('href="/view/sbm_wards?bbox=73.787,15.45,73.881,15.507"');
    expect(html).toContain('>View map</a>');
  });
  it('names the city map and its own ward count for a town that has one', () => {
    const html = townsHtml(findTowns(index, 'lucknow'));
    expect(html).toContain('Lucknow, Uttar Pradesh: <strong>110 wards</strong>');
    expect(html).toContain('On the Lucknow ward map');
    expect(html).toContain('href="/view/wards_lucknow"');
  });
  it('names the city map by its city, not the town\'s older name', () => {
    expect(townsHtml(findTowns(index, 'mysore'))).toContain('On the Mysuru ward map');
    expect(townsHtml(findTowns(index, 'bengaluru'))).toContain('On the Bengaluru ward map');
  });
  it('lists several towns', () => {
    const html = townsHtml(findTowns(index, 'aurangabad'));
    expect(html).toContain('Towns matching your search');
    expect(html.match(/<li>/g)).toHaveLength(2);
    expect(html).toContain('Maharashtra, 115 wards');
  });
  it('is empty for no town, and escapes what it shows', () => {
    expect(townsHtml([])).toBe('');
    const idx = buildTownIndex({ layers: ['sbm_wards'], towns: [['A<b>cde', 'Goa', 1, 74, 15, 74.1, 15.1, [], 0, 'a']] } as never, {}, {}, {});
    expect(townsHtml(findTowns(idx, 'abcde'))).not.toContain('<b>');
  });
  it('carries no em-dash', () => {
    expect(townsHtml(findTowns(index, 'aurangabad')) + townsHtml(findTowns(index, 'panaji'))).not.toContain('\u2014');
  });
});

describe('the built town list', () => {
  const built = JSON.parse(readFileSync(resolve(__dirname, '../../shared/town_index.json'), 'utf8'));
  it('has Panaji with its wards, framed in Goa', () => {
    const p = built.towns.find((t: unknown[]) => t[0] === 'Panaji');
    expect(p.slice(0, 3)).toEqual(['Panaji', 'Goa', 30]); // 31 rows, one a repeat
    expect(built.layers[p[8]]).toBe('sbm_wards');
    const [w, s, e, n] = p.slice(3, 7);
    expect(w).toBeGreaterThan(73.7);
    expect(e).toBeLessThan(74);
    expect(s).toBeGreaterThan(15.3);
    expect(n).toBeLessThan(15.6);
  });
  it('holds West Bengal\'s towns from its own ward map', () => {
    const wb = built.towns.filter((t: unknown[]) => built.layers[t[8] as number] === 'wb_amrut_wards');
    expect(wb.length).toBeGreaterThan(40);
    expect(wb.every((t: unknown[]) => t[1] === 'West Bengal')).toBe(true);
  });
  it('names no town after the source app\'s default (Canacona) outside Goa', () => {
    const canacona = built.towns.filter((t: unknown[]) => t[0] === 'Canacona');
    expect(canacona.map((t: unknown[]) => t[1])).toEqual(['Goa']);
  });
});

// An address that lists a town as one of its parts (owner, 2026-12-20): the town, if nothing in it is found, and
// not as the whole answer (exact: false), so a ward or locality the address names comes first.
describe('a town in an address', () => {
  it('is the comma part that is a whole town name', () => {
    expect(findTowns(index, 'Krishna Nagar, Maharani pet, Panaji').map((h) => [h.name, h.exact])).toEqual([['Panaji', false]]);
  });
  it('is not read out of a search with no commas ("schools panaji" stays a search for a layer)', () => {
    expect(findTowns(index, 'schools panaji')).toEqual([]);
  });
});
