// What the December 2026 reviews (code and Impeccable) found on the pages.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { NC_LABEL } from '../../shared/licences.mjs';
import { contributeUrl, noMatchOffers } from '../../shared/requested-by.mjs';
import { curatedItem } from '../scripts/layers-list.mjs';
import { TOKENS } from '../scripts/shared-chrome.mjs';

const read = (f: string) => readFileSync(resolve(__dirname, '..', f), 'utf8');
const layer = (id: string, source: string, nc = false) => ({ id, source, ...(nc ? { non_commercial: true } : {}) });

describe('All layers: another source under a layer', () => {
  it('says when that source is for non-commercial use only, beside its link', () => {
    const it_ = curatedItem({ level: 'states', label: 'States', count: '36', primary: layer('lgd_states', 'LGD'), others: [layer('soi_states', 'SOI'), layer('bhuvan_states', 'Bhuvan', true)] });
    expect(it_.alts[0]).not.toContain(NC_LABEL);
    expect(it_.alts[1]).toMatch(new RegExp(`Bhuvan</a>.*${NC_LABEL}`));
  });
  it('keeps a source, its label and its comma on one line', () => {
    const row = read('layers.html').split('<li ').find((r) => r.includes('href="/view/bhuvan_blocks"'))!;
    expect(row).toMatch(new RegExp(`<span class="lyr__alt"><a [^>]*bhuvan_blocks[^>]*>Bhuvan</a> <span[^>]*>${NC_LABEL}</span>,</span> <span class="lyr__alt">`));
  });
  it('on the page, every non-commercial layer that has a link also has the label', () => {
    const html = read('layers.html');
    const { layers } = JSON.parse(read('../catalog.json')) as { layers: { id: string; non_commercial?: boolean }[] };
    const nc = layers.filter((l) => l.non_commercial && html.includes(`href="/view/${l.id}"`));
    expect(nc.length).toBeGreaterThan(3);
    for (const l of nc) {
      const row = html.split('<li ').find((r) => r.includes(`href="/view/${l.id}"`))!;
      expect(row, l.id).toContain(NC_LABEL);
    }
  });
});

describe('the keyboard focus ring', () => {
  it('a page can draw it inside a control whose box would cut it off', () => {
    expect(TOKENS).toMatch(/outline-offset: var\(--focus-offset, 2px\) !important/);
    const css = read('layers.template.html');
    expect(css).toMatch(/\.where button, \.theme__toggle \{ --focus-offset: -[0-9]px; \}/);
    expect(css).not.toMatch(/focus-visible \{ outline-offset: -/); // the shared !important rule wins over this
  });
  it('shows on the chosen place, whose background is the ring colour', () => {
    expect(read('layers.template.html')).toMatch(/\.where button\[aria-pressed="true"\]:focus-visible \{ outline-color: var\(--bg-elevated\) !important; \}/);
  });
});

describe('a search cut in the middle of an emoji', () => {
  it('still makes its links', () => {
    for (const q of ['q'.repeat(119) + '😀', 'q'.repeat(118) + '😀', '\ud83d', 'a\ude00b']) {
      expect(() => noMatchOffers(q)).not.toThrow();
    }
    expect(contributeUrl('q'.repeat(119) + '😀')).toBe(`/preview?name=${'q'.repeat(119)}`);
    expect(contributeUrl('q'.repeat(118) + '😀')).toContain(encodeURIComponent('😀'));
  });
});

describe('reading text', () => {
  it('has one width for every page, set in letters', () => {
    expect(TOKENS).toMatch(/--measure: \d+em/);
    expect(TOKENS).toMatch(/\.page main :is\(p, ul, ol, dd\) \{ max-width: var\(--measure\); \}/);
    expect(TOKENS).toMatch(/\.prose :is\(p, ul, ol, dl\) \{ max-width: var\(--measure\); \}/);
    expect(TOKENS).toMatch(/\.page-lead \{[^}]*max-width: var\(--measure\)/);
  });
  it('does not leave one word alone on a last line', () => {
    expect(TOKENS).toMatch(/:is\(p, li, dd\) \{ text-wrap: pretty; \}/);
    expect(TOKENS).toMatch(/:is\(h2, h3\) \{ text-wrap: balance; \}/);
  });
});
