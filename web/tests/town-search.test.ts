import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { buildBodyHaystack, buildPrimaryHaystack, searchMatches, townWords } from '../../shared/search.mjs';
import { filterLayers } from '../functions/lib/catalog-api';

// "Panaji" found nothing: the search reads what a layer is and says, not the towns inside it. The towns of the
// all-India ward map (shared/town_index.json) now sit in its body haystack, for the site and the API alike.
const TOWNS = JSON.parse(readFileSync(resolve(__dirname, '../../shared/town_index.json'), 'utf8'));

describe('townWords', () => {
  it('gives each town and its other spellings, under the layer', () => {
    const w = townWords({ layers: ['sbm_wards', 'wb_amrut_wards'], towns: [['Panaji', 'Goa', 31, 0, 0, 0, 0, [], 0, 'a'],
      ['Kurduvadi', 'M', 1, 0, 0, 0, 0, ['Kurduwadi'], 0, 'b'], ['Durgapur', 'WB', 43, 0, 0, 0, 0, [], 1, 'c']] });
    expect(w).toEqual({ sbm_wards: 'Panaji Kurduvadi Kurduwadi', wb_amrut_wards: 'Durgapur' });
  });
  it('is empty for no index', () => {
    expect(townWords(null)).toEqual({});
  });
});

describe('the layer search finds a town', () => {
  const entries = [
    { primary: buildPrimaryHaystack({ label: 'Urban wards, all India (SBM)', level: 'sbm_wards', tags: ['goa'] }),
      body: buildBodyHaystack({ description: 'Ward boundaries for about 3,300 towns', places: townWords(TOWNS).sbm_wards }) },
    { primary: buildPrimaryHaystack({ label: 'Ports', level: 'ports', tags: ['harbour'] }),
      body: buildBodyHaystack({ description: 'Major and minor ports' }) },
  ];
  it('by its name and its older name', () => {
    expect(searchMatches(entries, 'panaji')).toEqual([true, false]);
    expect(searchMatches(entries, 'panjim')).toEqual([true, false]);
    expect(searchMatches(entries, 'panaji ward map')).toEqual([true, false]);
  });
  it('without a town name hiding a layer that is about the word', () => {
    expect(searchMatches(entries, 'ports')).toEqual([false, true]);
  });
});

describe('list_layers q finds a town (API, MCP)', () => {
  const layers = [
    { id: 'sbm_wards', level: 'sbm_wards', source: 'SBM', category: 'boundaries', tags: ['goa'] },
    { id: 'ports', level: 'ports', source: 'X', category: 'transport', tags: [] },
  ] as never[];
  it('returns the all-India ward map for "panaji" and "panjim"', () => {
    expect(filterLayers(layers, { q: 'panaji' }).map((l: { id: string }) => l.id)).toEqual(['sbm_wards']);
    expect(filterLayers(layers, { q: 'panjim' }).map((l: { id: string }) => l.id)).toEqual(['sbm_wards']);
  });
});
