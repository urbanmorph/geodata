// @vitest-environment happy-dom
// /layers: themes open and close; the box filters from /layer-index.json (the list carries no search text), and the
// place buttons keep one of on the ground, below ground, in the air. A ?q= arrival filters as soon as the index lands.
import { describe, it, expect, vi, beforeEach } from 'vitest';

vi.mock('../src/large-load', () => ({ markLargeViews: () => {} }));
vi.mock('../src/search-pop', () => ({ focusOnSlash: () => {} }));
const noteSearch = vi.fn();
vi.mock('../src/search-log', () => ({ noteSearch: (q: string) => noteSearch(q), noteOpened: () => {} }));

const INDEX = [
  { i: 'lgd_districts', p: 'districts district', b: 'lgd boundaries', t: 'Districts', s: '', h: '/view/lgd_districts', n: 4 },
  { i: 'lakes', p: 'lakes water', b: 'cwc', t: 'Lakes', s: '', h: '/view/lakes', n: 1 },
  { i: 'abcdefgh', p: 'ponds community submission', b: 'lakes', t: 'Ponds', s: '', h: '/c/abcdefgh' },
  { i: 'aquifers', p: 'aquifers water', b: 'cgwb lakes', t: 'Aquifers', s: '', h: '/view/aquifers', n: 1 },
];
const li = (id: string, n = 1, more = false) =>
  `<li class="lyr${more ? ' lyr--more' : ''}" id="lvl_${id}" data-id="${id}" data-layers="${n}"><a href="/view/${id}">${id}</a></li>`;
const part = (realm: string, cat: string, items: string, more = '') =>
  `<section class="part" id="${realm}-${cat}" data-realm="${realm}"><p class="part__n">x</p><ul>${items}</ul>${more}</section>`;
const theme = (id: string, n: number, parts: string) =>
  `<section class="theme" id="${id}"><h2><button class="theme__toggle" aria-expanded="false"><b class="theme__n">${n}</b><span class="theme__split">baked</span></button></h2><div class="theme__body">${parts}</div></section>`;

function page(url: string): void {
  history.replaceState(null, '', url);
  document.documentElement.className = 'js';
  document.body.innerHTML = `
    <input id="catalog-search"><p id="search-meta"></p>
    <div id="where"><button data-where="all" aria-pressed="true">All</button><button data-where="ground">On the ground</button><button data-where="below">Below ground</button></div>
    <section id="requested"><button data-req-more aria-expanded="false">Show all 3</button></section>
    <p id="catalog-empty" hidden></p>
    <div id="catalog-grid">
      ${theme('boundaries', 4, part('ground', 'boundaries', li('lgd_districts', 4)))}
      ${theme('water', 3, part('ground', 'water', li('lakes') + li('abcdefgh', 1, true), '<button data-show-more>Show all 2</button>') + part('below', 'water', li('aquifers')))}
    </div>`;
}
const $ = (sel: string) => document.querySelector<HTMLElement>(sel)!;
const shown = () => [...document.querySelectorAll<HTMLElement>('.lyr')].filter((el) => !el.closest('[hidden]')).map((el) => el.dataset.id);
const open = () => [...document.querySelectorAll('.theme.open')].map((t) => t.id);
const flush = async () => { for (let i = 0; i < 4; i++) await new Promise((r) => setTimeout(r, 0)); };
const type = async (q: string) => {
  const box = $('#catalog-search') as HTMLInputElement;
  box.value = q;
  box.dispatchEvent(new Event('input'));
  await flush();
};

let release: () => void;
const start = async (url = '/layers') => { page(url); await import('../src/layers'); };
beforeEach(() => {
  vi.resetModules();
  noteSearch.mockClear();
  Element.prototype.scrollIntoView = vi.fn();
  const gate = new Promise<void>((r) => { release = r; });
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    expect(url).toBe('/layer-index.json');
    await gate;
    return new Response(JSON.stringify(INDEX));
  }));
});

describe('/layers themes', () => {
  it('open and close from their row, and the address keeps the open one for Back and for sharing', async () => {
    await start();
    expect(open()).toEqual([]);
    $('#water .theme__toggle').click();
    expect(open()).toEqual(['water']);
    expect($('#water .theme__toggle').getAttribute('aria-expanded')).toBe('true');
    expect(location.hash).toBe('#water');
    $('#water .theme__toggle').click();
    expect(open()).toEqual([]);
    expect(location.hash).toBe('');
  });
  it('open for a link to the theme, to one of its parts, or to a layer in it', async () => {
    for (const hash of ['water', 'below-water', 'lvl_abcdefgh']) {
      vi.resetModules();
      await start(`/layers#${hash}`);
      expect(open(), hash).toEqual(['water']);
    }
    expect($('#ground-water').classList.contains('full')).toBe(true); // the layer was past "Show all"
  });
  it('an old link to a realm keeps that place', async () => {
    await start('/layers#below');
    expect(shown()).toEqual(['aquifers']);
    expect($('[data-where="below"]').getAttribute('aria-pressed')).toBe('true');
  });
  it('ignore a hash that is no theme, and one that is not valid', async () => {
    await start('/layers#community');
    expect(open()).toEqual([]);
    vi.resetModules();
    await start('/layers#%E0%A4%A');
    expect(open()).toEqual([]);
  });
  it('"Show all" opens the whole part, and the requested list', async () => {
    await start();
    $('[data-show-more]').click();
    expect($('#ground-water').classList.contains('full')).toBe(true);
    $('[data-req-more]').click();
    expect($('#requested').classList.contains('all')).toBe(true);
    expect($('[data-req-more]').textContent).toBe('Show fewer');
    $('[data-req-more]').click();
    expect($('[data-req-more]').textContent).toBe('Show all 3');
  });
});

describe('/layers filter', () => {
  it('?q= keeps every layer until the index lands, then filters, without logging the home search again', async () => {
    await start('/layers?q=district');
    expect(($('#catalog-search') as HTMLInputElement).value).toBe('district');
    expect(shown()).toHaveLength(4);
    release();
    await flush();
    expect(shown()).toEqual(['lgd_districts']);
    expect(open()).toEqual(['boundaries']);
    expect($('#search-meta').textContent).toBe('4 layers match "district"');
    expect(noteSearch).not.toHaveBeenCalled();
  });
  it('opens what matches with its counts, and puts everything back when cleared', async () => {
    release();
    await start();
    $('#boundaries .theme__toggle').click();
    await type('water');
    expect(shown()).toEqual(['lakes', 'aquifers']);
    expect(open()).toEqual(['water']);
    expect($('#water .theme__n').textContent).toBe('2');
    expect($('#water .theme__split').textContent).toBe('1 on the ground, 1 below ground');
    expect($('#requested').hidden).toBe(true);
    expect(noteSearch).toHaveBeenCalledWith('water');
    await type('');
    expect(shown()).toHaveLength(4);
    expect(open()).toEqual(['boundaries']);
    expect($('#water .theme__n').textContent).toBe('3');
    expect($('#water .theme__split').textContent).toBe('baked');
    expect($('#requested').hidden).toBe(false);
  });
  it('a place keeps its layers only, and a search looks inside that place', async () => {
    release();
    await start();
    $('[data-where="below"]').click();
    expect(shown()).toEqual(['aquifers']);
    expect($('#boundaries').hidden).toBe(true);
    expect($('#search-meta').textContent).toBe('1 layer below ground');
    // "lakes" is the name of a layer on the ground; below ground only a description has it
    await type('lakes');
    expect(shown()).toEqual(['aquifers']);
    $('[data-where="all"]').click();
    expect(shown()).toEqual(['lakes']);
  });
  it('nothing found: says so, offers the way out, and clears', async () => {
    release();
    await start();
    await type('zzzz <b>');
    expect($('#catalog-empty').hidden).toBe(false);
    expect($('#catalog-empty').innerHTML).toContain('zzzz &lt;b&gt;');
    $('[data-clear-search]').click();
    expect(shown()).toHaveLength(4);
    expect($('#catalog-empty').hidden).toBe(true);
  });
  it('a failed index leaves the list as it was', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('', { status: 503 })));
    await start();
    await type('water');
    expect(shown()).toHaveLength(4);
  });
});
