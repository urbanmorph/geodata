import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, it, expect } from 'vitest';
import { rankHits, hitsHtml, moveActive, type Hit } from '../src/search-pop';
import { requestLayerUrl, contributeUrl, contributeNameFrom } from '../../shared/requested-by.mjs';

const hits: Hit[] = [
  { title: 'Districts (2024)', sub: '785 districts · LGD', href: '/view/lgd_districts' },
  { title: 'Ahmedabad (AMC) Wards', sub: '48 wards · OpenCity', href: '/view/wards_ahmedabad' },
  { title: 'Urban wards, all India', sub: '70,417 wards', href: '/view/sbm_wards' },
];

describe('rankHits', () => {
  it('keeps matches only, title matches first, then catalogue order, capped', () => {
    const r = rankHits(hits, [true, true, true], 'ahmedabad', 2);
    expect(r.map((h) => h.href)).toEqual(['/view/wards_ahmedabad', '/view/lgd_districts']);
    expect(rankHits(hits, [false, true, false], 'x', 5)).toHaveLength(1);
  });
});

describe('hitsHtml', () => {
  it('renders options with ids, escaped, and a link to all matches when there are more', () => {
    // 5 matching rows holding 7 layers: the link counts layers.
    const html = hitsHtml(hits.slice(0, 2), { rows: 5, layers: 7 }, 'ward <b>');
    expect(html.match(/role="option"/g)).toHaveLength(2);
    expect(html).toContain('id="search-hit-0"');
    expect(html).toContain('href="/view/lgd_districts"');
    expect(html).toContain('See all 7 matching layers');
    expect(html).not.toContain('<b>');
  });

  it('no link when every matching row is shown, however many layers they hold', () => {
    expect(hitsHtml(hits.slice(0, 2), { rows: 2, layers: 6 }, 'x')).not.toContain('See all');
  });

  it('says so when nothing matches, and offers to request the layer with the search filled in', () => {
    const html = hitsHtml([], { rows: 0, layers: 0 }, 'anganwadi pune');
    expect(html).toContain('No layer matches');
    expect(html).toContain('href="/take-part?q=anganwadi%20pune#request"');
    expect(html).toContain('Request this layer');
  });

  it('wraps the no-match offers, so the page can hide them when a ward answer already answers the search', () => {
    const html = hitsHtml([], { rows: 0, layers: 0 }, 'husainabad');
    expect(html).toMatch(/^<div class="search-pop__none">[\s\S]*Request this layer[\s\S]*<\/div>$/);
    // "Hussainabad is ward 59 in Lucknow" above, then "No layer matches" and "Request this layer"
    // under it, offered a map we already have (search review, 2026-12-11).
    const page = readFileSync(resolve(__dirname, '../index.template.html'), 'utf8');
    expect(page).toContain('.ward-answer:not([hidden], [data-near]) + .search-pop__results .search-pop__none { display: none; }');
  });

  it('first offers to add the data, for someone who has it, with the search as its name', () => {
    const html = hitsHtml([], { rows: 0, layers: 0 }, 'bus depots kerala');
    expect(html).toContain('<a class="search-pop__all" href="/preview?name=bus%20depots%20kerala">Have this data? Add it' +
      '<small class="search-pop__hint">Share your file, it&#39;s credited to you</small></a>');
    expect(html).toContain('Request this layer<small class="search-pop__hint">Free; we check it can be built</small>');
    expect(html.indexOf('Have this data?')).toBeLessThan(html.indexOf('Request this layer'));
  });
});

describe('moveActive', () => {
  it('moves down and up, wrapping, starting from none', () => {
    expect(moveActive(-1, 'ArrowDown', 3)).toBe(0);
    expect(moveActive(2, 'ArrowDown', 3)).toBe(0);
    expect(moveActive(0, 'ArrowUp', 3)).toBe(2);
    expect(moveActive(-1, 'ArrowUp', 3)).toBe(2);
    expect(moveActive(1, 'Tab', 3)).toBe(1);
    expect(moveActive(-1, 'ArrowDown', 0)).toBe(-1);
  });
});

describe('contributeUrl', () => {
  it('opens the Contribute page with the search as the layer name (capped like the name field)', () => {
    expect(contributeUrl('a&b')).toBe('/preview?name=a%26b');
    expect(contributeUrl('  ')).toBe('/preview');
    expect(decodeURIComponent(contributeUrl('x'.repeat(300)).split('=')[1])).toHaveLength(120);
  });

  it('the Contribute page reads the name back, trimmed and capped', () => {
    expect(contributeNameFrom(new URL('https://x' + contributeUrl('bus depots & stands')).search)).toBe('bus depots & stands');
    expect(contributeNameFrom('?name=' + 'y'.repeat(300))).toHaveLength(120);
    expect(contributeNameFrom('?category=water')).toBe('');
  });
});

describe('requestLayerUrl', () => {
  it('opens the request form on /docs with the search filled in', () => {
    expect(requestLayerUrl('a&b')).toBe('/take-part?q=a%26b#request');
    expect(requestLayerUrl('')).toBe('/take-part#request');
  });
});
