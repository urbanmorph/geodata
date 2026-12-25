// The card for a place leaves out what a drawing program wrote about its shape: Greater Bengaluru's wards opened
// with tessellate, extrude and visibility (found 2026-12-25). The data and the downloads keep every column.
import { describe, it, expect } from 'vitest';
import { popupEntries } from '../src/popup-value';

const names = (props: Record<string, unknown>, max = 10) => popupEntries(props, max).map(([k]) => k);

describe('popupEntries', () => {
  it('leaves out drawing fields and spare row ids, so they take no room from the ten shown', () => {
    expect(names({ ward: 11, tessellate: -1, extrude: 0, visibility: -1, drawOrder: 2, id2: 'ward_369_final.88', Shape_Area: 0.1, Corporation: 'South' }, 2))
      .toEqual(['ward', 'Corporation']);
  });
  it('keeps codes, ids people use, and areas that are data', () => {
    const props = { ward_id: 7, id: 3, area_ha: 12, st_code: 29, 'visibility_km': 4 };
    expect(names(props)).toEqual(Object.keys(props));
  });
  it('shows them when the place has nothing else', () => {
    expect(names({ OBJECTID_1: 4, Shape_Length: 9, note: '' })).toEqual(['OBJECTID_1', 'Shape_Length']);
  });
});
