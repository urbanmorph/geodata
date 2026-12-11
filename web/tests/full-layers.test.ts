import { describe, it, expect } from 'vitest';
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

// The home page and /about say plainly what the maps here do that Google My Maps (5 MB, 2,000
// rows) can't (owner, 2026-12-11). The counts come from the catalog at build time.
const page = (name: string) => resolve(__dirname, '..', name);
const catalog = JSON.parse(readFileSync(resolve(__dirname, '../../catalog.json'), 'utf8'));
type L = { id: string; rows: number; category: string; attribution?: { primary?: { name: string } } };
const layers: L[] = catalog.layers;
const rows = (id: string) => layers.find((l) => l.id === id)!.rows;
const fmt = (n: number) => n.toLocaleString('en-IN');
const built = existsSync(page('index.html')) && existsSync(page('about.html'));
const html = (name: string) => readFileSync(page(name), 'utf8');
const escHtml = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');

describe.runIf(built)('every layer in full: the My Maps limits, said plainly', () => {
  const examples = (h: string) => {
    expect(h).toContain(`<a data-full-ex href="/view/gs_wildlife">${fmt(rows('gs_wildlife'))} wildlife areas</a>`);
    expect(h).toContain(`<a data-full-ex href="/view/nhp_hospitals">${fmt(rows('nhp_hospitals'))} hospitals</a>`);
  };
  it('/about: one sentence', () => {
    const h = html('about.html');
    expect(h).not.toContain('<!-- FULL_LAYERS -->');
    expect(h).toContain('Google My Maps officially opens files of up to 5 MB and 2,000 rows.');
    expect(h).toContain('View map on bharatlas has no such limit');
    examples(h);
  });
  it('home: a block under the pills, My Maps\' limit beside the maps here, not a run of text', () => {
    const h = html('index.html');
    expect(h).not.toContain('<!-- FULL_LAYERS_BLOCK -->');
    const block = h.slice(h.indexOf('<aside class="limits"'), h.indexOf('</aside>', h.indexOf('<aside class="limits"')));
    expect(block).toMatch(/<dt>Google My Maps<\/dt><dd>Up to 5 MB and 2,000 rows a file<\/dd>/);
    expect(block).toMatch(/<div class="limits__row limits__row--here"><dt>View map on bharatlas<\/dt><dd><strong>No limit\.<\/strong>/);
    expect(block).toContain('Filter it in View map and download that part.');
    examples(block);
    expect(h.indexOf('class="quick-search"')).toBeLessThan(h.indexOf('<aside class="limits"')); // below the pills
  });
  it('the home page carries a pool to pick two examples from, each a layer too big for My Maps, no wards', () => {
    const m = html('index.html').match(/<aside class="limits"[^>]*data-pool="([^"]*)"/);
    const pool: { href: string; text: string }[] = JSON.parse(m![1].replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/&#39;/g, "'"));
    expect(pool.length).toBeGreaterThanOrEqual(4);
    for (const ex of pool) {
      const l = layers.find((x) => `/view/${x.id}` === ex.href)!;
      expect(l, ex.href).toBeTruthy();
      expect(ex.text.startsWith(fmt(l.rows)), ex.text).toBe(true);
      expect(l.category).not.toBe('city-wards');
    }
  });
  it('/about says it under Download, where the file is chosen', () => {
    const h = html('about.html');
    const download = h.slice(h.indexOf('<span class="k">Download</span>'), h.indexOf('<span class="k">Compare</span>'));
    expect(download).toContain('View map on bharatlas has no such limit');
  });
});

describe.runIf(built)('/about: sources come from the layers, so they never drift', () => {
  it('names every source a layer credits, once, in the FAQ; the old footer list is gone', () => {
    const h = html('about.html');
    // The visible FAQ, after the structured-data copy in <head> (where "&" is written \u0026).
    const faq = h.slice(h.lastIndexOf('What data sources does bharatlas use?'), h.lastIndexOf('What licences apply?'));
    expect(faq).toMatch(/<strong>Agriculture (&amp;|&) land use\.<\/strong>/); // grouped under each theme's own name
    const missing = [...new Set(layers.map((l) => l.attribution!.primary!.name))].filter((n) => !faq.includes(escHtml(n)) && !faq.includes(n));
    expect(missing, missing.join(' | ')).toEqual([]);
    expect(h).not.toContain('<strong>Data sources:</strong>');
    expect(h).not.toContain('The full list of sources is at the foot of this page');
  });
  it('answers why a KML won\'t open in Google My Maps', () => {
    const h = html('about.html');
    expect(h, h.slice(h.indexOf('KML files open'), h.indexOf('KML files open') + 10) || 'question missing').toMatch(/Why won(&#39;|'|&#x27;)t some KML files open in Google My Maps?/);
    expect(h).toMatch(/up to 5 MB and 2,000 rows/);
    expect(h).toContain('View map on bharatlas shows the whole layer.');
  });
});
