// Ward names in the home search (owner, 2026-12-05): people search a ward or area by name ("Husainabad"),
// find no layer, and ask for one. The search now answers with the ward first. Names are matched loosely
// (doubled letters, ee/i, oo/u, spaces), from a word start, and a city in the query narrows them.
import { describe, it, expect } from 'vitest';
import { buildWardNames, findWards, wardNamesHtml, nameKey } from '../src/ward-names';

const sidecars = [
  { id: 'wards_lucknow', place: 'Lucknow', rows: [{ no: '59', name: 'Hussainabad' }, { no: '37', name: 'Ismail Ganj 1st' },
    { no: '41', name: 'Ismail Ganj 2nd' }, { no: '17', name: 'Hazarat Ganj' }, { no: '46', name: 'Golaganj Peer Jaleel' }] },
  { id: 'wards_pune', place: 'Pune', rows: [{ no: '1', name: 'Kalas Dhanori' }, { no: '2', name: '' }] },
  { id: 'wards_pune_2025', place: 'Pune', rows: [{ no: '1', name: 'Kalas Dhanori Lohegaon' }] },
  { id: 'wards_jaipur', place: 'Jaipur', rows: [{ no: '9', name: 'Ramganj' }] },
];
// the city's current map comes first in the order (ward-places.ts); its other maps are kept, titled
const order = ['wards_lucknow', 'wards_pune_2025', 'wards_pune', 'wards_jaipur'];
const idx = buildWardNames(sidecars, order, {}, { wards_pune: 'Pune Wards (2017)' });

describe('the ward name index', () => {
  it("keeps every map, a city's current one first and its others titled, and drops wards without a name", () => {
    expect(idx.layers).toEqual([['wards_lucknow', 'Lucknow', 5, ''], ['wards_pune_2025', 'Pune', 1, ''],
      ['wards_pune', 'Pune', 2, 'Pune Wards (2017)'], ['wards_jaipur', 'Jaipur', 1, '']]);
    expect(idx.wards).toContainEqual([1, '1', 'Kalas Dhanori Lohegaon']);
    expect(idx.wards.some(([, , n]) => n === '')).toBe(false);
  });
  it("groups maps by the city list, not the sidecar's own label", () => {
    const two = [{ id: 'wards_bengaluru_gba', place: 'Greater Bengaluru', rows: [{ no: '1', name: 'A' }] },
      { id: 'wards_bengaluru_bbmp_2022', place: 'BBMP', rows: [{ no: '1', name: 'B' }] }];
    const cityOf = { wards_bengaluru_gba: 'Bengaluru', wards_bengaluru_bbmp_2022: 'Bengaluru' };
    expect(buildWardNames(two, ['wards_bengaluru_gba', 'wards_bengaluru_bbmp_2022'], cityOf, { wards_bengaluru_bbmp_2022: 'BBMP 2022' }).layers)
      .toEqual([['wards_bengaluru_gba', 'Bengaluru', 1, ''], ['wards_bengaluru_bbmp_2022', 'Bengaluru', 1, 'BBMP 2022']]);
  });
});

describe("a name on a city's other map", () => {
  it('is answered from the current map when both have it, and from the other map, named, when only it has it', () => {
    const both = buildWardNames([{ id: 'cur', place: 'B', rows: [{ no: '5', name: 'Jayamahal' }] },
      { id: 'old', place: 'B', rows: [{ no: '9', name: 'Jayamahal' }, { no: '186', name: 'Koramangala' }] }],
    ['cur', 'old'], {}, { old: 'BBMP 2022' });
    expect(findWards(both, 'jayamahal')).toEqual([{ layerId: 'cur', city: 'B', no: '5', name: 'Jayamahal', total: 1, other: '' }]);
    const [k] = findWards(both, 'koramangala');
    expect(k).toMatchObject({ layerId: 'old', no: '186', other: 'BBMP 2022' });
    expect(wardNamesHtml([k])).toContain('On BBMP 2022, 1 of 2 wards in B');
  });
});

describe('finding a ward by its name', () => {
  it('matches spellings that differ by doubled letters, ee/i, oo/u and spaces', () => {
    expect(nameKey('Hussainabad')).toBe(nameKey('Husainabad'));
    expect(nameKey('Peer')).toBe(nameKey('Pir'));
    expect(findWards(idx, 'Husainabad').map((w) => w.name)).toEqual(['Hussainabad']);
    expect(findWards(idx, 'ismailganj').map((w) => w.name)).toEqual(['Ismail Ganj 1st', 'Ismail Ganj 2nd']);
  });

  it('answers with the ward, its number, its city and its map', () => {
    expect(findWards(idx, 'husainabad lucknow')).toEqual([{ layerId: 'wards_lucknow', city: 'Lucknow', no: '59',
      name: 'Hussainabad', total: 5, other: '' }]);
  });

  it('matches from the start of a word, not inside one', () => {
    expect(findWards(idx, 'jaleel').map((w) => w.name)).toEqual(['Golaganj Peer Jaleel']);
    expect(findWards(idx, 'abad')).toEqual([]);   // inside "Hussainabad": too loose
  });

  it('narrows to a city named in the query, and finds nothing for a city with no such ward', () => {
    expect(findWards(idx, 'ramganj').map((w) => w.city)).toEqual(['Jaipur']);
    expect(findWards(idx, 'ramganj lucknow')).toEqual([]);
  });

  it('needs four letters of a name, and leaves "ward 9 ahmedabad" to the ward-number answer', () => {
    expect(findWards(idx, 'ism')).toEqual([]);
    expect(findWards(idx, 'lucknow')).toEqual([]);
    expect(findWards(idx, 'ward 59 lucknow')).toEqual([]);
  });

  it('puts an exact name first and gives at most three', () => {
    const many = buildWardNames([{ id: 'wards_x', place: 'X', rows: ['Ram Nagar North', 'Ram Nagar', 'Ram Nagar East', 'Ram Nagar West']
      .map((name, i) => ({ no: String(i + 1), name })) }], ['wards_x']);
    expect(findWards(many, 'ram nagar').map((w) => w.name)).toEqual(['Ram Nagar', 'Ram Nagar North', 'Ram Nagar East']);
  });
});

describe('localities from an official list', () => {
  const loc = buildWardNames([
    { id: 'wards_c', place: 'C', rows: [{ no: '3', name: '', localities: ['Sector 16', 'Sector 22'] },
      { no: '4', name: '', localities: ['Sector 22A', 'Kanhai', 'Kanhai Village'] },
      { no: '5', name: 'Sector 22', localities: ['Sector 22', 'Burail'] }] },
  ], ['wards_c']);
  it('are indexed per ward, once, leaving out one that is the ward name again', () => {
    expect(loc.places).toEqual([[0, '3', 'Sector 16'], [0, '3', 'Sector 22'], [0, '4', 'Sector 22A'], [0, '4', 'Kanhai'],
      [0, '4', 'Kanhai Village'], [0, '5', 'Burail']]);
  });
  it('answer after an exact ward name and before a longer one, a ward once', () => {
    expect(findWards(loc, 'sector 22').map((h) => [h.no, h.name, h.locality ?? false]))
      .toEqual([['5', 'Sector 22', false], ['3', 'Sector 22', true], ['4', 'Sector 22A', true]]);
    expect(findWards(loc, 'kanhai').map((h) => h.no)).toEqual(['4']);
  });
  it('read "<locality> is in ward N, <city>"', () => {
    expect(wardNamesHtml(findWards(loc, 'burail'))).toContain('Burail is in <strong>ward 5</strong>, C');
  });
  it('an index without localities still answers', () => {
    const { places: _, ...old } = loc;
    expect(findWards(old, 'sector 22').map((h) => h.no)).toEqual(['5']);
  });
});

describe('the answer above the results', () => {
  it('names the ward and links its map', () => {
    const html = wardNamesHtml(findWards(idx, 'husainabad'));
    expect(html).toContain('Hussainabad is <strong>ward 59</strong> in Lucknow');
    expect(html).toContain('href="/view/wards_lucknow"');
  });
  it('lists several matches, each with its map', () => {
    const html = wardNamesHtml(findWards(idx, 'ismail ganj'));
    expect(html).toContain('Wards matching your search');
    expect(html.match(/href="\/view\/wards_lucknow"/g)).toHaveLength(2);
  });
  it('is empty for no match, and escapes names', () => {
    expect(wardNamesHtml([])).toBe('');
    expect(wardNamesHtml([{ layerId: 'w', city: 'C', no: '1', name: '<b>', total: 1, other: '' }])).toContain('&lt;b&gt;');
  });
});

// A search written as an address (owner, 2026-12-20): commas part its places, and the data decides which words
// make a name.
describe('a ward name in an address', () => {
  it('reads each comma part in turn, in the city another part names', () => {
    expect(findWards(idx, 'Sri Hussainabad, Chowk, Lucknow').map((w) => w.name)).toEqual(['Hussainabad']);
    expect(findWards(idx, 'Chowk, Ramganj, Jaipur').map((w) => w.name)).toEqual(['Ramganj']);
  });
  it('finds the words that are a whole name, and only a whole one', () => {
    expect(findWards(idx, 'near ramganj jaipur').map((w) => w.name)).toEqual(['Ramganj']);
    expect(findWards(idx, 'sri ismail lucknow')).toEqual([]); // "Ismail" only starts "Ismail Ganj 1st"
  });
  it('tries some of the words only in a city the search names', () => {
    expect(findWards(idx, 'near ramganj')).toEqual([]);
  });
});
