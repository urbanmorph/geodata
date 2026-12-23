// The search box on a map page (map-search.ts) and the home search's pincode answer.
// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { closeMapSearch, findUrl, looksIn, mountMapSearch, placeInUrl, resultHtml, unmountMapSearch } from '../src/map-search';
import { pincodeHtml, pincodeIn } from '../src/search-answer';

const agara = { name: '560034', context: 'Agara, Bangalore South, Karnataka', bbox: [77.6, 12.9, 77.7, 13] as [number, number, number, number], via: 'Agara' };

describe('the search box', () => {
  it('says which columns it looks in, in plain words', () => {
    expect(looksIn({ name: 'Pincode', also: ['Office_Name'] })).toBe('Looks in Pincode and Office name.');
    expect(looksIn({ name: ['a_name', 'b'], also: ['iata_code', ['c', 'd']] })).toBe('Looks in A name, IATA code and C.');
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
    expect(u.searchParams.get('find')).toBe('560034');
    expect(u.searchParams.has('at')).toBe(false);
    expect(placeInUrl(u.search)).toEqual({ ...agara, via: '' });
    expect(findUrl(u.href, null)).toBe('/view/datagov_pincodes?utm_source=x#a');
  });
  it('trusts no extent from a link that is not in India or not four numbers', () => {
    for (const b of ['', '1,2,3', '77,12,x,13', '0,51,1,52', '78,12,77,13']) expect(placeInUrl(`?find=x&bbox=${b}`), b).toBeNull();
    expect(placeInUrl('?bbox=77,12,78,13')).toBeNull();
    expect(placeInUrl('?find=x&bbox=77,12,77,12')).toMatchObject({ bbox: [77, 12, 77, 12] });
  });
});

describe('a place from a link, and a map that closes', () => {
  const index = { version: 2, url: 'https://d/x.idx', bytes: 9, dir: [0, 9] as [number, number], places: 1, search: { name: 'n' } };
  const hooks = { goTo: vi.fn(async () => ({ n: 'x' })), clear: vi.fn(), rowsHtml: () => 'rows', makeRoom: vi.fn() };
  const mount = (search: string) => {
    history.replaceState(null, '', `/view/x${search}`);
    document.body.innerHTML = '<div id="map"></div>';
    mountMapSearch(document.getElementById('map')!, index, hooks);
  };
  beforeEach(() => { vi.clearAllMocks(); vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {}))); });
  afterEach(() => { unmountMapSearch(); vi.unstubAllGlobals(); });

  it('opens the very place with no search, and moves focus to its card', async () => {
    mount('?find=Talab&in=Udaliyas&bbox=74.1,25.1,74.2,25.2');
    await Promise.resolve();
    expect(hooks.goTo).toHaveBeenCalledWith({ name: 'Talab', context: 'Udaliyas', bbox: [74.1, 25.1, 74.2, 25.2], via: '' }, index);
    expect(document.activeElement!.textContent).toBe('Talab');
    expect(fetch).not.toHaveBeenCalled();
    expect(closeMapSearch()).toBe(true);
    expect(location.search).toBe('');
    expect(closeMapSearch()).toBe(false);
  });
  it('does nothing more once the map has closed', async () => {
    let answer!: (r: Response) => void;
    vi.stubGlobal('fetch', vi.fn(() => new Promise((ok) => { answer = ok; })));
    mount('?find=Pune');
    unmountMapSearch();
    answer(new Response('', { status: 500 }));
    await new Promise((r) => setTimeout(r, 5));
    expect(hooks.goTo).not.toHaveBeenCalled();
    expect(location.search).toBe('?find=Pune');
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
    expect(html).toContain('href="/view/datagov_pincodes?find=560034&amp;in=Agara%2C+Bangalore+South%2C+Karnataka&amp;bbox=77.6%2C12.9%2C77.7%2C13"');
    expect(pincodeHtml('999999', [agara])).toBe('');
  });
});
