import { describe, it, expect } from 'vitest';
import { searchAnswerHtml, wantsVillage } from '../src/search-answer';
import type { WardHit } from '../src/ward-names';
import type { TownHit } from '../src/town-names';
import type { TownWard } from '../src/town-wards';

const ward = (name: string): WardHit => ({ layerId: 'wards_lucknow', city: 'Lucknow', no: '59', name, total: 110, other: '' });
const tward = (name: string): TownWard => ({
  name, no: '12', town: 'Kashipur', state: 'Uttarakhand', townWards: 54, layer: 'sbm_wards', bbox: [78.97, 29.2, 78.99, 29.22],
});
const town = (name: string, exact: boolean): TownHit => ({
  name, state: 'Jharkhand', wards: 13, bbox: [83.97, 24.5, 84.02, 24.55], layer: 'sbm_wards', city: '', cityName: '', id: 's1', exact,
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
  it('answers another town\'s ward by name after a city map\'s ward, and before the start of a town name', () => {
    expect(searchAnswerHtml([ward('Chamunda Vihar')], [], [tward('Chamunda Vihar')])).toContain('ward 59</strong> in Lucknow');
    const html = searchAnswerHtml([], [town('Chamundapur', false)], [tward('Chamunda Vihar')]);
    expect(html).toContain('Chamunda Vihar is <strong>ward 12</strong> in Kashipur');
  });
  it('lists another town\'s ward with a town of its name', () => {
    const html = searchAnswerHtml([], [town('Sitapur', true)], [tward('Sitapur')]);
    expect(html).toContain('Places matching your search');
    expect(html).toContain('ward 12, Kashipur, Uttarakhand');
  });
  it('falls back to the start of a town name, and to nothing', () => {
    expect(searchAnswerHtml([], [town('Panaji', false)])).toContain('Panaji, Jharkhand');
    expect(searchAnswerHtml([], [])).toBe('');
  });
});

describe('a comma search left open to a village', () => {
  const ward = (city: string) => [{ city }] as never[];
  const town = (exact: boolean) => [{ name: 'Muzaffarpur', exact }] as never[];
  it('is, when the wards found are in towns it does not name', () => {
    expect(wantsVillage('madhopur, muzaffarpur', ward('Lucknow'), town(false), [{ town: 'Gorakhpur' }] as never[])).toBe(true);
  });
  it('is not, with a ward of the town it names, a whole town, or no comma', () => {
    expect(wantsVillage('chamunda vihar, kashipur', [], [], [{ town: 'Kashipur' }] as never[])).toBe(false);
    expect(wantsVillage('madhopur, lucknow', ward('Lucknow'), [], [])).toBe(false);
    expect(wantsVillage('panaji, goa', [], town(true), [])).toBe(false);
    expect(wantsVillage('madhopur muzaffarpur', [], [], [])).toBe(false);
  });
});
