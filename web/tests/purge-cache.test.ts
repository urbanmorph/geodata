// After a deploy, CI purges the pages Cloudflare would otherwise serve stale for
// up to a day (stale-while-revalidate=86400 in _headers): the prerendered pages,
// every /view/<id> (built from index.html) and the catalog/discovery files.
import { describe, it, expect, vi } from 'vitest';
// @ts-expect-error: plain .mjs script
import { purgeUrls, chunks, purgeTwice, SECOND_PASS_MS } from '../scripts/purge-cache.mjs';

const catalog = { layers: [{ id: 'lgd_states' }, { id: 'wards_ahmedabad' }, { id: 'c_abc', provenance: 'community' }] };

describe('purgeUrls', () => {
  const urls: string[] = purgeUrls(catalog, 'https://bharatlas.com');

  it('covers every prerendered page and the data/discovery files', () => {
    for (const p of ['/', '/index.html', '/about', '/docs', '/preview', '/mcp', '/privacy', '/terms', '/catalog.json', '/sitemap.xml', '/llms.txt']) {
      expect(urls).toContain(`https://bharatlas.com${p}`);
    }
  });

  it('covers every layer page, community bakes included', () => {
    expect(urls).toContain('https://bharatlas.com/view/lgd_states');
    expect(urls).toContain('https://bharatlas.com/view/wards_ahmedabad');
    expect(urls).toContain('https://bharatlas.com/view/c_abc');
  });

  it("covers every layer's share card (edge-cached for 30 days) and the site share images", () => {
    expect(urls).toContain('https://bharatlas.com/og/view/lgd_states.png');
    expect(urls).toContain('https://bharatlas.com/og/view/wards_ahmedabad.png');
    expect(urls).toContain('https://bharatlas.com/og-default.png');
  });
  it('has no duplicates', () => {
    expect(new Set(urls).size).toBe(urls.length);
  });
});

describe('chunks', () => {
  it('splits into Cloudflare-sized batches (30 URLs per purge request)', () => {
    const c = chunks(Array.from({ length: 65 }, (_, i) => i), 30);
    expect(c.map((x: number[]) => x.length)).toEqual([30, 30, 5]);
  });
});

// 2026-12-25: a location still on the old deployment saved the old /layers again half a minute after the purge.
describe('purgeTwice', () => {
  it('purges, waits longer than a location takes to catch up, and purges again', async () => {
    const steps: string[] = [];
    const wait = vi.fn(async (ms: number) => { steps.push(`wait ${ms}`); });
    await purgeTwice(async () => { steps.push('purge'); }, wait);
    expect(steps).toEqual(['purge', `wait ${SECOND_PASS_MS}`, 'purge']);
    expect(SECOND_PASS_MS).toBeGreaterThanOrEqual(60_000);
  });
});
