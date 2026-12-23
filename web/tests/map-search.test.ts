// The search box on a map page (map-search.ts) and the home search's pincode answer.
// @vitest-environment happy-dom
import { describe, it, expect } from 'vitest';
import { findUrl, looksIn, resultHtml } from '../src/map-search';
import { pincodeHtml, pincodeIn } from '../src/search-answer';

const agara = { name: '560034', context: 'Agara, Bangalore South, Karnataka', bbox: [77.6, 12.9, 77.7, 13] as [number, number, number, number], via: 'Agara' };

describe('the search box', () => {
  it('says which columns it looks in, as the data names them', () => {
    expect(looksIn({ name: 'Pincode', also: ['Office_Name'] })).toBe('Looks in Pincode and Office Name.');
    expect(looksIn({ name: ['a_name', 'b'], also: ['iata_code', ['c', 'd']] })).toBe('Looks in a name, iata code and c.');
    expect(looksIn({ name: 'Name' })).toBe('Looks in Name.');
  });
  it('lists a place with where it is and the code it was found by, escaped', () => {
    expect(resultHtml(agara, 2)).toContain('id="map-search-2"');
    expect(resultHtml({ ...agara, via: 'BLR' }, 2)).toContain('>560034<span class="map-search__via">BLR</span>');
    expect(resultHtml(agara, 2), 'not said twice').not.toContain('map-search__via');
    expect(resultHtml({ ...agara, name: '<b>', context: '"x"', via: '' }, 0)).not.toContain('<b>');
  });
  it('puts the place in the address, in place of any other, and takes it out', () => {
    const at = 'https://bharatlas.com/view/datagov_pincodes?at=12.9,77.6&utm_source=x#a';
    const u = new URL(findUrl(at, agara), at);
    expect(u.searchParams.get('find')).toBe('560034, Agara, Bangalore South, Karnataka');
    expect(u.searchParams.has('at')).toBe(false);
    expect(findUrl(u.href, null)).toBe('/view/datagov_pincodes?utm_source=x#a');
  });
});

describe("the home search's pincode answer", () => {
  it('reads a pincode that stands alone', () => {
    expect(pincodeIn('560034')).toBe('560034');
    expect(pincodeIn('narayan vihar, jaipur, rajasthan 302020')).toBe('302020');
    for (const q of ['0560034', '056003', '5600345', '56003', '']) expect(pincodeIn(q), q).toBeNull();
  });
  it('names the post office and opens the map on it', () => {
    const html = pincodeHtml('560034', [agara]);
    expect(html).toContain('Pincode <strong>560034</strong>');
    expect(html).toContain('href="/view/datagov_pincodes?find=560034%2C%20Agara%2C%20Bangalore%20South%2C%20Karnataka"');
    expect(pincodeHtml('999999', [agara])).toBe('');
  });
});
