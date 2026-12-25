// Option B (Nov 2026): every layer lives on /layers, one section per theme with
// a theme index; the home page stays lean (hero, India map, Browse by theme)
// and searches a small inline index of the same rows instead of the full list.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const read = (f: string) => readFileSync(resolve(__dirname, '..', f), 'utf8');
const layers = read('layers.html');
const home = read('index.html');
const catalog = JSON.parse(read('../catalog.json')) as { layers: { id: string; level: string; provenance?: string }[] };

type L = { id: string; level: string; provenance?: string; requested_by?: unknown; fetched_at?: string; non_commercial?: boolean };
const curated = (catalog.layers as L[]).filter((l) => l.provenance !== 'community');
const sum = (ns: number[]) => ns.reduce((a, b) => a + b, 0);

/** Each theme on the page: its id, the count it shows, and its parts (realm, count shown, layers listed). */
const themes = layers.split('<section class="theme"').slice(1).map((html) => ({
  html,
  id: html.match(/ id="([a-z-]+)"/)![1],
  n: Number(html.match(/class="theme__n">(\d+)</)![1]),
  parts: html.split('<section class="part"').slice(1).map((part) => ({
    html: part,
    id: part.match(/ id="([a-z-]+)"/)![1],
    realm: part.match(/data-realm="([a-z]+)"/)![1],
    n: Number(part.match(/class="part__n">(\d+) layer/)![1]),
    listed: sum([...part.matchAll(/<li class="lyr[^>]*data-layers="(\d+)"/g)].map((m) => Number(m[1]))),
  })),
}));

describe('/layers', () => {
  it('is a content page titled All layers, with the search box', () => {
    expect(layers).toMatch(/<body class="page"/);
    expect(layers).toMatch(/<h1 class="page-title">All layers<\/h1>/);
    expect(layers).toContain('id="catalog-search"');
  });
  // Owner, 2026-12-25: "Water" twice, once under each of below and on the ground, was confusing.
  it('names each theme once, at its plain id (/layers#water)', () => {
    const ids = themes.map((t) => t.id);
    expect(ids.length).toBeGreaterThan(8);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).toContain('water');
  });
  it('splits a theme into labelled parts: on the ground, below ground, in the air', () => {
    const names: Record<string, string> = { ground: 'On the ground', below: 'Below ground', air: 'In the air' };
    for (const t of themes) {
      const order = t.parts.map((p) => p.realm);
      expect(order, t.id).toEqual(['ground', 'below', 'air'].filter((r) => order.includes(r)));
      for (const p of t.parts) {
        expect(p.id).toBe(`${p.realm}-${t.id}`); // the old links to a section still land
        expect(p.html).toContain(`<h3 class="part__title">${names[p.realm]}</h3>`);
      }
    }
    expect(themes.find((t) => t.id === 'water')!.parts.map((p) => p.realm)).toEqual(['ground', 'below']);
  });
  it('counts add up: a part is its layers, a theme its parts, the page its themes', () => {
    for (const t of themes) {
      for (const p of t.parts) expect(p.listed, p.id).toBe(p.n);
      expect(sum(t.parts.map((p) => p.n)), t.id).toBe(t.n);
    }
    expect(sum(themes.map((t) => t.n))).toBe(Number(layers.match(/(\d+) layers · \d+ themes/)![1]));
  });
  it('has no duplicate ids', () => {
    const ids = [...layers.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]);
    expect(ids.filter((id, i) => ids.indexOf(id) !== i)).toEqual([]);
  });
  it('reaches every curated layer: its own link, or "Also from" beside the layer it is an alternate of', () => {
    const list = layers.slice(layers.indexOf('id="catalog-grid"'));
    for (const l of curated) expect(list, l.id).toContain(`href="/view/${l.id}"`);
    expect(list).toMatch(/<p class="lyr__alts">Also from <span class="lyr__alt"><a href="\/view\/soi_districts">SOI<\/a>/);
  });
  it('labels a non-commercial layer', () => {
    const li = layers.match(/<li class="lyr[^>]*data-id="bengaluru_lake_drain_buffers"[\s\S]*?<\/li>/)![0];
    expect(li).toContain('Non-commercial only');
  });
  it('lists a long part eight at a time when the theme has another, so the next part is in sight', () => {
    const [ground] = themes.find((t) => t.id === 'water')!.parts;
    expect((ground.html.match(/<li class="lyr"/g) || []).length).toBe(8);
    expect(ground.html).toMatch(new RegExp(`<button [^>]*data-show-more>Show all ${ground.n}</button>`));
    expect(themes.find((t) => t.id === 'boundaries')!.html).not.toContain('data-show-more');
  });
  it('points to mugilu, the sister site, for live air and weather', () => {
    expect(themes.flatMap((t) => t.parts).find((p) => p.realm === 'air')!.html).toMatch(/<a [^>]*href="https:\/\/mugilu\.live"/);
  });
  it('without JS every theme is open: only html.js hides a closed one', () => {
    expect(read('public/q-precheck.js')).toMatch(/classList\.add\('js'\)/);
    expect(read('layers.template.html')).toMatch(/\.js \.theme:not\(\.open\) \.theme__body \{ display: none; \}/);
  });
  it('loads its own script, not the home page bundle', () => {
    expect(layers).toContain('src="/src/layers.ts"');
    expect(layers).not.toContain('src="/src/main.ts"');
  });
});

// Owner, 2026-12-25: every requested layer is on top, each time one is added, without anyone remembering to.
describe('/layers opens with the requested layers', () => {
  const box = layers.slice(layers.indexOf('id="requested"'), layers.indexOf('id="catalog-grid"'));
  const asked = curated.filter((l) => l.requested_by);
  const ids = [...box.matchAll(/href="\/view\/([a-z0-9_]+)"/g)].map((m) => m[1]);
  it('all of them, above the themes, newest first', () => {
    expect([...ids].sort()).toEqual(asked.map((l) => l.id).sort());
    const dates = ids.map((id) => asked.find((l) => l.id === id)!.fetched_at!.slice(0, 10));
    expect(dates).toEqual([...dates].sort().reverse());
    expect(box).toContain(`>Show all ${asked.length}</button>`);
  });
  it('each with its theme symbol, its name, who asked and any non-commercial label', () => {
    const item = box.match(/<a class="req__a" href="\/view\/bengaluru_lake_drain_buffers"[\s\S]*?<\/a>/)![0];
    expect(item).toContain('class="legend-glyph"');
    expect(item).toContain('Requested by Subbaiah TS');
    expect(item).toContain('Non-commercial only');
  });
  it('and they lead their part of the theme', () => {
    for (const p of themes.flatMap((t) => t.parts)) {
      const flags = [...p.html.matchAll(/<li class="lyr[\s\S]*?<\/li>/g)].map((m) => m[0].includes('req-badge'));
      expect(flags, p.id).toEqual([...flags].sort((a, b) => Number(b) - Number(a)));
    }
  });
});

describe('lean home page', () => {
  it('no longer carries the layer list', () => {
    expect(home).not.toContain('id="catalog-grid"');
    expect(home).not.toMatch(/<section class="row row--curated/);
  });
  it('links the themes and an "all layers" button to /layers', () => {
    const cards = [...home.matchAll(/<a class="theme-card[^"]*" href="([^"]+)"/g)].map((m) => m[1]);
    expect(cards.length).toBeGreaterThan(5);
    for (const h of cards) expect(h).toMatch(/^\/layers(#[a-z-]+|\?q=community)$/);
    expect(home).toMatch(/<a class="btn btn--line"[^>]*href="\/layers">See all \d+ layers<\/a>/);
  });
  it('has one card per theme, on its /layers section with the same count, and points to mugilu', () => {
    const cards = [...home.matchAll(/<a class="theme-card" href="\/layers#([a-z-]+)">[\s\S]*?<span class="count">(\d+)<\/span>/g)].map((m) => [m[1], Number(m[2])]);
    expect(cards).toEqual(themes.map((t) => [t.id, t.n]));
    expect(home).toMatch(/see <a href="https:\/\/mugilu\.live"[^>]*>mugilu<\/a>, our sister site/);
  });
  it('searches /layer-index.json, which matches the /layers rows one for one', () => {
    // Fetched on the search's first focus, so the home page carries no list.
    expect(read('src/catalog-filter.ts')).toContain("fetch('/layer-index.json')");
    expect(read('src/main.ts')).toContain('fetchLayerIndex(');
    const index = JSON.parse(read('public/layer-index.json')) as { i: string; t: string; h: string; n?: number }[];
    // Every row, in page order, is one entry of the index, by its id.
    const rowIds = [...layers.matchAll(/<li class="lyr[^>]*data-id="([^"]+)"/g)].map((m) => m[1]);
    expect(rowIds.length).toBeGreaterThan(10);
    expect(index.map((e) => e.i)).toEqual(rowIds);
    // Curated rows open their map or their /layers anchor; community layers
    // (production builds only, from D1) open their /c/<id> page.
    // Each entry says how many layers its row holds, as the row's data-layers does.
    const rowLayers = [...layers.matchAll(/data-layers="(\d+)"/g)].map((m) => Number(m[1]));
    expect(index.map((e) => e.n ?? 1)).toEqual(rowLayers);
    for (const e of index) expect(e.h).toMatch(/^\/view\/[a-z0-9_]+$|^\/layers#[a-z0-9_]+$|^\/c\/[A-Za-z0-9_-]+$/);
  });
  it('is back under 85 KB gzipped', async () => {
    const { gzipSync } = await import('node:zlib');
    expect(gzipSync(home).length).toBeLessThan(85 * 1024);
  });
});

// The date a layer was fetched: its page's dateModified, and the order of the requested box.
describe('catalogue dates', () => {
  it('every requested layer has one, and the undated ones only go down', () => {
    const undated = catalog.layers.filter((l) => !l.fetched_at);
    expect(undated.filter((l) => l.requested_by).map((l) => l.id)).toEqual([]);
    expect(undated.length).toBeLessThanOrEqual(0);
  });
});

describe('/layers weight', () => {
  it('filters from /layer-index.json: rows carry no search haystacks or unused data-*', () => {
    expect(read('src/layers.ts')).toContain('fetchLayerIndex(');
    for (const attr of ['data-search-primary', 'data-search-body', 'data-title', 'data-sub', 'data-href', 'data-provenance', 'data-source', 'data-level', 'data-created']) {
      expect(layers, attr).not.toContain(`${attr}=`);
    }
  });
  it('ships without source indentation (about 1 KB gzipped)', () => {
    expect(layers).not.toMatch(/\n[ \t]+/);
  });
  // CI's build, with live download counts and community entries, runs about 1.7 KB heavier than a local one
  it('is under 50 KB gzipped', async () => {
    const { gzipSync } = await import('node:zlib');
    expect(gzipSync(layers).length).toBeLessThan(50 * 1024);
  });
});

describe('/layers is a first-class page', () => {
  it('is in the nav, the sitemap, the cache headers, the cache purge and the build', () => {
    expect(home).toMatch(/<a href="\/layers"[^>]*>Layers<\/a>/);
    expect(read('public/sitemap.xml')).toContain('<loc>https://bharatlas.com/layers</loc>');
    expect(read('public/_headers')).toMatch(/^\/layers\n\s+Cache-Control:/m);
    expect(read('scripts/purge-cache.mjs')).toContain("'/layers'");
    expect(read('vite.config.ts')).toContain("layers: resolve(__dirname, 'layers.html')");
  });
});
