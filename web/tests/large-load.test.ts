// @vitest-environment happy-dom
// One rule for every layer the map must download whole (no map tiles): if the
// file is large, or would be slow on this connection, say so and let the reader
// choose before fetching it (owner, 2026-11-18: generic, never per layer).
import { describe, it, expect, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { largeLoadHtml, markLargeViews } from '../src/large-load';
import { largeMapAttrs, largeMapTag, wholeFileBytes, inlineMapLink, loadCost, LARGE_BYTES, SLOW_SECONDS } from '../../shared/large-load.mjs';

const MB = 1024 * 1024;

describe('loadCost', () => {
  it('is large over the size limit, whatever the connection', () => {
    expect(loadCost(LARGE_BYTES + 1).large).toBe(true);
    expect(loadCost(101 * MB, 100).large).toBe(true);
  });
  it('is large when the reported connection would take too long', () => {
    // 8 MB at 2 Mbps is about 34 s
    const c = loadCost(8 * MB, 2);
    expect(c.seconds).toBeGreaterThan(SLOW_SECONDS);
    expect(c.large).toBe(true);
  });
  it('small and quick loads straight away; unknown speed judges by size alone', () => {
    expect(loadCost(2 * MB, 10).large).toBe(false);
    expect(loadCost(8 * MB).large).toBe(false);
    expect(loadCost(8 * MB).seconds).toBeNull();
  });
  it('an unknown size never blocks', () => {
    expect(loadCost(null).large).toBe(false);
  });
});

describe('largeLoadHtml', () => {
  it('states the size and, when known, the time; offers to load or download', () => {
    const html = largeLoadHtml(loadCost(101 * MB, 5), '/api/dl/geoboundaries/IND_ADM3.geojson');
    expect(html).toMatch(/101\.0 MB/);
    expect(html).toMatch(/about 3 min on this connection/);
    expect(html).toMatch(/<button[^>]*data-load[^>]*>Load it<\/button>/);
    expect(html).toMatch(/<a[^>]*href="\/api\/dl\/geoboundaries\/IND_ADM3.geojson"[^>]*download[^>]*>Download instead<\/a>/);
  });
  it('without a speed estimate it gives the size only', () => {
    expect(largeLoadHtml(loadCost(44 * MB), '/x')).not.toMatch(/on this connection/);
  });
});

describe('the map asks before downloading a whole file', () => {
  it('confirms before fetching the GeoJSON', () => {
    const map = readFileSync(resolve(__dirname, '../src/map.ts'), 'utf8');
    const i = map.indexOf('await confirmLargeLoad(');
    expect(i).toBeGreaterThan(0);
    expect(i).toBeLessThan(map.indexOf('await fetch(layer.geojson.url)'));
  });
  it('closing the map clears any open card, so it cannot load an old layer later', () => {
    const map = readFileSync(resolve(__dirname, '../src/map.ts'), 'utf8');
    expect(map).toMatch(/export function closeLayer\(\) \{\n  clearLargeLoad\(document\);/);
    expect(readFileSync(resolve(__dirname, '../src/large-load.ts'), 'utf8')).toMatch(/clearLargeLoad\(container\);[^\n]*\n  if \(!cost\.large\)/);
  });
});

describe('a link to a large map says so up front', () => {
  it('over the limit: the size in the title, and a "Large map" label', () => {
    expect(largeMapAttrs(101 * MB)).toBe(' data-load-bytes="105906176" title="Loads one 101.0 MB file in full"');
    expect(largeMapTag(101 * MB)).toMatch(/^<span class="badge badge--large"><svg class="large-icon"[^>]*aria-hidden="true"[\s\S]*<\/svg>Large map, 101\.0 MB<\/span>$/);
  });
  it('a small whole-file layer looks plain but carries its size for the speed rule', () => {
    expect(largeMapAttrs(2 * MB)).toBe(' data-load-bytes="2097152"');
    expect(largeMapTag(2 * MB)).toBe('');
  });
  it('tiled layers carry nothing (tiles load what is on screen)', () => {
    expect(wholeFileBytes({ pmtiles: { url: 'p', bytes: 9e9 }, geojson: { url: 'g', bytes: 9e9 } })).toBeNull();
    expect(wholeFileBytes({ geojson: { url: 'g', bytes: 7 } })).toBe(7);
    expect(largeMapAttrs(null) + largeMapTag(null)).toBe('');
  });
});

describe('inline links to a large map (alternate sources) keep their text and gain the mark', () => {
  it('large: hourglass before the name, size in title and label', () => {
    const html = inlineMapLink('/view/gb_adm3', 101 * MB, 'geoBoundaries');
    expect(html).toMatch(/^<a href="\/view\/gb_adm3" class="link--large" data-load-bytes="105906176" title="Loads one 101\.0 MB file in full"/);
    expect(html).toMatch(/aria-label="geoBoundaries: loads one 101\.0 MB file in full"/);
    expect(html).toMatch(/<svg class="large-icon"[\s\S]*<\/svg>geoBoundaries<\/a>$/);
  });
  it('small or tiled: a plain link', () => {
    expect(inlineMapLink('/view/soi_subdistricts', null, 'SOI')).toBe('<a href="/view/soi_subdistricts">SOI</a>');
  });
});

describe('markLargeViews (the speed rule in the page)', () => {
  it('labels a layer that would be slow here, once, and leaves its other sources alone', () => {
    vi.stubGlobal('navigator', { connection: { downlink: 1 } });
    document.body.innerHTML = `<a class="lyr__a" href="/view/x" data-load-bytes="${8 * MB}"><span class="lyr__name">X</span></a>` +
      `<a class="lyr__a" href="/view/y" data-load-bytes="1000"><span class="lyr__name">Y</span></a><a href="/view/z" data-load-bytes="${8 * MB}">Z</a>`;
    markLargeViews(document);
    markLargeViews(document);
    expect([...document.querySelectorAll('a')].map((a) => a.querySelectorAll('.badge--large').length)).toEqual([1, 0, 0]);
    vi.unstubAllGlobals();
  });
});
