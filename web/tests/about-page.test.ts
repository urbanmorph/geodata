// /about says what is true today (rewrite of 2026-12-05): counts come from the build,
// the licence list from catalog.json, and the claims the audit found false are gone.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const web = resolve(__dirname, '..');
const read = (f: string) => readFileSync(resolve(web, f), 'utf8');
const about = read('about.html');
const main = about.slice(about.indexOf('<main'), about.indexOf('</main>'));
const text = main.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const catalog = JSON.parse(read('../catalog.json'));
const layersPage = read('layers.html');

describe('/about counts follow the build', () => {
  const [, total, themes] = layersPage.match(/(\d+) layers · (\d+) themes/)!;
  it('the layer and theme totals are the ones /layers prints', () => {
    expect(text).toContain(`${total} layers in ${themes} themes`);
  });
  it('the three realms and their counts add up to the total', () => {
    const realms = [...text.matchAll(/(Below ground|On the ground|In the air) \((\d+)\)/g)];
    expect(realms.map((m) => m[1])).toEqual(['Below ground', 'On the ground', 'In the air']);
    expect(realms.reduce((n, m) => n + Number(m[2]), 0)).toBe(Number(total));
  });
  it('names every licence a layer carries, with the non-commercial count', () => {
    for (const lic of new Set(catalog.layers.map((l: { licence?: string }) => l.licence).filter(Boolean))) {
      expect(text, lic as string).toContain(lic as string);
    }
    const nc = catalog.layers.filter((l: { non_commercial?: boolean }) => l.non_commercial).length;
    expect(text).toMatch(new RegExp(`${nc} layers? [^.]*non-commercial use only`));
  });
  it('leaves no placeholder unfilled', () => {
    expect(main).not.toMatch(/<!-- [A-Z0-9_]+ -->/);
  });
});

describe('/about states the current facts', () => {
  it('uses the owner-approved licence line and the name "Add a map"', () => {
    expect(text).toContain('Open data, credited to its source. A few layers are for non-commercial use only and say so.');
    expect(text).toContain('Add a map');
  });
  it('gives the API limits and the hosted MCP server', () => {
    expect(text).toContain('120 requests a minute');
    expect(text).toContain('60 a minute');
    expect(main).toContain('https://bharatlas.com/mcp');
    // The point lookups show only in a build with POINT_PROFILES on, as on /docs.
    if (read('docs.html').includes('/api/v1/ground')) expect(main).toContain('/api/v1/ground');
    else expect(main).not.toContain('/api/v1/ground');
  });
  it('lists every upload format and the size cap', () => {
    for (const f of ['GeoJSON', 'KML', 'KMZ', 'GPX', 'TCX', 'Parquet', '500 MB']) expect(text).toContain(f);
  });
  it('explains taking part: requests, support, grants, Useful and Report a problem', () => {
    for (const s of ['Request a layer', 'Rs 1,000', 'any number of', 'Grants', 'Useful', 'Report a problem']) expect(text).toContain(s);
    expect(main).toContain('href="/take-part"');
  });
  it('names the base maps truthfully', () => {
    for (const s of ['bharatlas Minimal', 'Streets', 'OpenTopoMap', 'Esri']) expect(text).toContain(s);
  });
  it('points to dated releases for citing, and explains pdgi.org', () => {
    expect(main).toContain('href="/releases"');
    expect(text).toContain('SHA-256');
    expect(text).toContain('w3id.org');
    expect(text).toMatch(/People's Digital Goods and Infrastructure/);
  });
  it('says when it was last updated', () => {
    expect(main).toMatch(/Last updated <time datetime="\d{4}-\d{2}-\d{2}">/);
  });
});

describe('/about drops the claims that were false', () => {
  for (const [what, re] of [
    ['no rate limits', /no rate limits/i],
    ['Google sourcing its base map from OSM', /Google and bharatlas both/i],
    ['upvotes', /upvote/i],
    ['every layer in every format', /any layer whole as/i],
    ['villages too large to download', /too large for single-file/i],
    ['alternate sources on any card', /on any card/i],
    ['the word catalog', /\bcatalog(ue)?\b/i],
    ['em-dashes', /—/],
  ] as const) {
    it(what, () => expect(text).not.toMatch(re));
  }
});
