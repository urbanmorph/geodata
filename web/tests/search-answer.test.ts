import { describe, it, expect } from 'vitest';
import { searchAnswerHtml } from '../src/search-answer';
import type { WardHit } from '../src/ward-names';
import type { TownHit } from '../src/town-names';

const ward = (name: string): WardHit => ({ layerId: 'wards_lucknow', city: 'Lucknow', no: '59', name, total: 110, other: '' });
const town = (name: string, exact: boolean): TownHit => ({
  name, state: 'Jharkhand', wards: 13, bbox: [83.97, 24.5, 84.02, 24.55], layer: 'sbm_wards', city: '', cityName: '', exact,
});

describe('searchAnswerHtml: the answer above the home search results', () => {
  it('answers a whole town name with the town', () => {
    const html = searchAnswerHtml([ward('Panajipur')], [town('Panaji', true)]);
    expect(html).toContain('Panaji, Jharkhand: <strong>13 wards</strong>');
    expect(html).not.toContain('Panajipur');
  });
  it('answers a ward name before the start of a town name', () => {
    const html = searchAnswerHtml([ward('Hussainganj')], [town('Hussainabad', false)]);
    expect(html).toContain('Hussainganj is <strong>ward 59</strong> in Lucknow');
  });
  it('lists both when a name is a town and a ward', () => {
    const html = searchAnswerHtml([ward('Hussainabad')], [town('Hussainabad', true)]);
    expect(html).toContain('Places matching your search');
    expect(html).toContain('ward 59, Lucknow');
    expect(html).toContain('Jharkhand, 13 wards');
    expect(html.indexOf('ward 59')).toBeLessThan(html.indexOf('Jharkhand'));
  });
  it('falls back to the start of a town name, and to nothing', () => {
    expect(searchAnswerHtml([], [town('Panaji', false)])).toContain('Panaji, Jharkhand');
    expect(searchAnswerHtml([], [])).toBe('');
  });
});
