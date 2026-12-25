// The home page counts LAYERS, not cards: one card can hold a level's primary
// source plus its alternates (Districts: LGD, SOI, Bhuvan, geoBoundaries).
// Reads the prerendered index.html and layers.html (npm test runs prerender
// first). The entries live on /layers; the home page's theme cards count them.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const html = readFileSync(resolve(__dirname, '..', 'index.html'), 'utf8');
const list = readFileSync(resolve(__dirname, '..', 'layers.html'), 'utf8');
const catalog = JSON.parse(readFileSync(resolve(__dirname, '..', '..', 'catalog.json'), 'utf8')) as {
  layers: { id: string; level: string; provenance?: string }[];
};

// Every theme's entries: a curated one has its level as id, a community one none.
const themes = list.split('<section class="theme"').slice(1).map((sec) => ({
  id: sec.match(/^ id="([^"]+)"/)![1],
  n: Number(sec.match(/<span class="theme__n">(\d+)</)![1]),
  rows: [...sec.matchAll(/<li class="lyr[^"]*"(?: id="([^"]+)")? data-id="[^"]+" data-layers="(\d+)"/g)].map((m) => ({ level: m[1], layers: Number(m[2]) })),
}));
const sum = (rows: { layers: number }[]) => rows.reduce((n, r) => n + r.layers, 0);
const seeAll = () => Number(html.match(/href="\/layers">See all (\d+) layers<\/a>/)?.[1]);

describe('home page layer counts', () => {
  it('every curated entry says how many layers it holds', () => {
    const rows = themes.flatMap((t) => t.rows).filter((r) => r.level);
    expect(rows.length).toBeGreaterThan(10);
    for (const r of rows) {
      expect(r.layers, r.level).toBe(catalog.layers.filter((l) => l.level === r.level && l.provenance !== 'community').length);
    }
  });

  it('"See all N layers" counts every layer on /layers', () => {
    expect(seeAll()).toBe(sum(themes.flatMap((t) => t.rows)));
  });

  it("each theme's count, here and there, is the layers it lists", () => {
    for (const t of themes) {
      expect(t.n, t.id).toBe(sum(t.rows));
      expect(html, t.id).toMatch(new RegExp(`href="/layers#${t.id}">[\\s\\S]*?<span class="count">${t.n}</span>`));
    }
  });
});

describe('home hero', () => {
  it('states the layer count, matching "See all N layers"', () => {
    expect(html).toMatch(new RegExp(`<span class="search-meta__layers">${seeAll()} layers</span>`));
  });

  it('says when the data was last updated (newest layer fetch date)', () => {
    const newest = catalog.layers.map((l) => (l as { fetched_at?: string }).fetched_at || '').sort().pop()!.slice(0, 10);
    expect(html).toContain(`<span class="search-meta__updated">updated <time datetime="${newest}">`);
  });

  it('lists the most downloaded layers under "Most popular", with counts', () => {
    const sec = html.match(/<section[^>]*id="popular"[^>]*>([\s\S]*?)<\/section>/)?.[1] || '';
    const items = [...sec.matchAll(/<a class="popular-item" href="\/view\/([a-z0-9_]+)"><span class="popular-item__name">[^<]+<\/span><span class="popular-item__count">[^<]+<\/span><\/a>/g)].map((m) => m[1]);
    expect(items.length).toBeGreaterThanOrEqual(6);
    for (const id of items) expect(catalog.layers.some((l) => l.id === id), id).toBe(true);
  });

  it('offers quick searches that each find at least one layer', async () => {
    const { filterCards } = await import('../src/catalog-filter');
    const index = JSON.parse(readFileSync(resolve(__dirname, '..', 'public', 'layer-index.json'), 'utf8')) as { p: string; b: string }[];
    const cards = index.map((e) => ({ primary: e.p, body: e.b }));
    const nav = html.match(/<nav class="quick-search"[^>]*>([\s\S]*?)<\/nav>/)?.[1] || '';
    const queries = [...nav.matchAll(/href="\/\?q=([^"]+)"/g)].map((m) => decodeURIComponent(m[1].replace(/\+/g, ' ')));
    expect(queries.length).toBeGreaterThanOrEqual(4);
    for (const q of queries) expect(filterCards(cards, q).totalMatches, q).toBeGreaterThan(0);
  });

  it('says it is open, and describes every theme card it links to /layers', () => {
    expect(html).toContain('Free and open data. No sign-up.');
    const cards = [...html.matchAll(/<a class="theme-card" href="\/layers#([a-z-]+)">[\s\S]*?<\/a>/g)];
    expect(cards.map((c) => c[1])).toEqual(themes.map((t) => t.id));
    for (const c of cards) expect(c[0], c[1]).toMatch(/<span class="theme-card__desc">[^<]{10,}<\/span>/);
  });

  it('offers Find my ward under the search box (tests/home-hero pins where)', () => {
    expect(html).toMatch(/<button[^>]*id="find-my-ward"[^>]*>[\s\S]*?Find my ward<\/button>/);
  });
});

describe('home page weight', () => {
  it('does not inline the catalog (the map fetches it when it opens)', () => {
    expect(html).not.toContain('id="catalog-data"');
  });
  // The weight budget itself is in tests/layers-page.test.ts (lean home, < 85 KB).
});

describe('the search index carries what the search dropdown shows', () => {
  it('every entry has a title, a subtitle and a link', () => {
    const index = JSON.parse(readFileSync(resolve(__dirname, '..', 'public', 'layer-index.json'), 'utf8')) as { t: string; s: string; h: string }[];
    expect(index.length).toBeGreaterThan(10);
    for (const e of index) {
      expect(e.t, JSON.stringify(e).slice(0, 80)).toBeTruthy();
      expect(e.s).toBeTruthy();
      expect(e.h).toMatch(/^(\/view\/[a-z0-9_]+|\/c\/[A-Za-z0-9_-]+)$/);
    }
  });
});
