// The search box on a map page (map-search.ts) and the home search's pincode answer.
// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { closeMapSearch, findUrl, looksIn, mountMapSearch, placeInUrl, resultHtml, suits, unmountMapSearch } from '../src/map-search';
import { countLine, reach } from '../src/count-around';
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
  const hooks = { goTo: vi.fn(async () => ({ n: 'x' })), goToArea: vi.fn(async () => ({ line: 'This map has 28 here.', props: null })), clear: vi.fn(), rowsHtml: () => 'rows', makeRoom: vi.fn() };
  const scope = { layerId: 'x', extent: [68, 6, 98, 38] as [number, number, number, number] };
  const mount = (search: string, ix: typeof index | null = index) => {
    history.replaceState(null, '', `/view/x${search}`);
    document.body.innerHTML = '<div id="map"></div>';
    mountMapSearch(document.getElementById('map')!, ix, scope, hooks);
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
  it('takes a map to a place it does not name, and says what is there', async () => {
    for (const ix of [index, null]) {
      vi.clearAllMocks();
      mount('?find=Kodagu&in=Karnataka&bbox=75.3,11.9,76.2,12.8&area=1', ix);
      await new Promise((r) => setTimeout(r, 0));
      expect(hooks.goTo).not.toHaveBeenCalled();
      expect(document.querySelector('.map-find')!.textContent).toContain('This map has 28 here.');
      expect(location.search).toContain('area=1');
      unmountMapSearch();
    }
  });
  it('Enter never opens the last search\'s result while the next is still being read', async () => {
    mount('', null);
    const input = document.querySelector('input')!;
    const type = async (v: string) => { input.value = v; input.dispatchEvent(new Event('input')); await new Promise((r) => setTimeout(r, 200)); };
    await type('12.97, 77.59');
    expect(document.querySelectorAll('[role=option]')).toHaveLength(1);
    await type('pune'); // its files never arrive
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
    await Promise.resolve();
    expect(hooks.goToArea).not.toHaveBeenCalled();
  });
  it('goes to a typed point, with or without names of its own', async () => {
    mount('?find=12.97,77.59', null);
    await new Promise((r) => setTimeout(r, 0));
    expect(hooks.goToArea).toHaveBeenCalledWith(expect.objectContaining({ bbox: [77.59, 12.97, 77.59, 12.97] }));
    expect(document.querySelector('input')!.placeholder).toBe('Go to a place on this map');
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

describe('which places suit a map', () => {
  const p = (layer: string, where = true) => ({ layer, where, label: '', name: '', context: '', bbox: [0, 0, 0, 0] as [number, number, number, number], via: '' });
  const ALL = ['lgd_states', 'lgd_districts', 'sbm_wards', 'lgd_subdistricts', 'lgd_villages'];
  const ix = (pieces?: boolean) => ({ version: 2, url: '', bytes: 0, dir: [0, 0] as [number, number], places: 1, search: { name: 'n', pieces } });
  it('offers what is inside: talukas and villages on a map of districts', () => {
    expect(ALL.filter((l) => suits('lgd_districts', ix())(p(l)))).toEqual(['sbm_wards', 'lgd_subdistricts', 'lgd_villages']);
    expect(ALL.filter((l) => suits('hospitals', ix())(p(l)))).toEqual(ALL);
    expect(ALL.filter((l) => suits('landslides', null)(p(l)))).toEqual(ALL);
  });
  it('offers no villages on rivers and roads, and nowhere a river or station', () => {
    expect(ALL.filter((l) => suits('wris_rivers', ix(true))(p(l)))).not.toContain('lgd_villages');
    expect(suits('hospitals', ix())(p('wris_rivers', false))).toBe(false);
  });
});

describe('how many lie around a place', () => {
  it('reaches from the middle to the corner, at least 5 km, and gives up past 200', () => {
    expect(reach([75.3, 11.9, 76.2, 12.8])).toBe(70);
    expect(reach([77, 12, 77, 12])).toBe(5);
    expect(reach([68, 8, 97, 37])).toBeNull();
  });
  it('says it plainly, none too', () => {
    expect(countLine(123456, 70, 'Kodagu', false)).toBe('This map has 1,23,456 within 70 km of the middle of Kodagu.');
    expect(countLine(615, 30, 'Kodagu', false, true)).toBe('This map has at least 615 within 30 km of the middle of Kodagu.');
    expect(countLine(0, 5, 'Agumbe', true)).toBe('This map has nothing within 5 km of Agumbe.');
  });
});
