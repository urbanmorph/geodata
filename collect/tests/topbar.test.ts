// collect's header keeps people inside bharatlas (audit P8): the bharatlas logo
// goes home, and a row of the atlas's main places sits under the header. They
// open in the same window, so the way back is the same as the way there.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { collectTopbarHtml } from '../src/topbar';
import { footerLinksHtml } from '../../shared/footer.mjs';

const html = collectTopbarHtml();
const css = readFileSync(resolve(__dirname, '../src/styles.css'), 'utf8');
const touch = css.match(/@media \(pointer: coarse\), \(max-width: 640px\) \{([\s\S]*?)\n\}/)?.[1] ?? '';
const tall = touch.match(/([^{}]*)\{[^}]*min-height: 44px/g)?.join(' ') ?? '';

describe("collect's header links back to bharatlas", () => {
  it('the bharatlas logo goes to the atlas home', () => {
    expect(html).toMatch(/<a class="brand" href="https:\/\/bharatlas\.com\/"><svg class="brand-mark"/);
  });

  it("names the atlas's main places in a labelled nav", () => {
    const nav = html.match(/<nav class="atlas-nav" aria-label="bharatlas">([\s\S]*?)<\/nav>/)?.[1] ?? '';
    expect([...nav.matchAll(/<a href="([^"]+)">([^<]+)<\/a>/g)].map((m) => [m[2], m[1]])).toEqual([
      // Take part holds Add a map, as in the atlas's own header (owner, 2026-12-05).
      ['All layers', 'https://bharatlas.com/layers'],
      ['Take part', 'https://bharatlas.com/take-part'],
    ]);
  });

  it('opens bharatlas in the same window, header and footer alike', () => {
    expect(html).not.toContain('target=');
    expect(footerLinksHtml({ absolute: true })).not.toContain('target=');
  });
});

describe('header and footer links are 44 px tall on phones (audit P14)', () => {
  for (const sel of ['.atlas-nav a', '.foot-note a']) {
    it(sel, () => expect(tall).toContain(sel));
  }
});
