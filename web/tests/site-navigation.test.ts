// Site navigation for phones and the installed app (no browser chrome, no back
// button): one grouped footer on every page that reaches every page, and a
// breadcrumb trail under the header that always matches the BreadcrumbList JSON-LD.
import { describe, it, expect } from 'vitest';
import { readFileSync, readdirSync, existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { FOOTER_GROUPS, footerHtml } from '../../shared/footer.mjs';
import { breadcrumbList, breadcrumbsHtml, trailOf, layerTrail } from '../../shared/breadcrumbs.mjs';
import { STATIC_PAGES, SITE_ORIGIN } from '../../shared/sitemap.mjs';
// @ts-expect-error: plain .mjs
import { renderNav, FOOTER } from '../scripts/shared-chrome.mjs';
// @ts-expect-error: plain .mjs
import { crumbs } from '../scripts/seo-head.mjs';
// @ts-expect-error: plain .mjs
import { renderReleasesIndex, renderReleaseDataset } from '../scripts/releases-page.mjs';
import { renderViewPage } from '../functions/lib/render-view';
import { buildViewDataset, buildViewContent } from '../functions/lib/view-dataset';

const web = resolve(__dirname, '..');
const read = (f: string) => readFileSync(resolve(web, f), 'utf8');
const templates = readdirSync(web).filter((f) => f.endsWith('.template.html'));

// The page each site path is built from, to check #anchors against.
const TEMPLATE_OF: Record<string, string> = { '/': 'index.template.html' };
for (const t of templates) TEMPLATE_OF['/' + t.replace('.template.html', '')] = t;
const sitePaths = new Set(STATIC_PAGES.map((p) => p.loc.slice(SITE_ORIGIN.length)));

/** [name, href] of each link in a breadcrumb <nav>. The current page has no link: its href is null. */
function visibleTrail(html: string): Array<[string, string | null]> {
  const nav = html.match(/<nav class="crumbs[^"]*" aria-label="Breadcrumb">([\s\S]*?)<\/nav>/)?.[1];
  if (!nav) return [];
  return [...nav.matchAll(/<li>(?:<a href="([^"]+)">([^<]*)<\/a>|<span aria-current="page">([^<]*)<\/span>)<\/li>/g)]
    .map((m) => [m[2] ?? m[3], m[1] ?? null]);
}
const unesc = (s: string) => s.replace(/&amp;/g, '&').replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>');
/** The BreadcrumbList in a page's JSON-LD blocks, as [name, path]. */
function ldTrail(html: string): Array<[string, string]> {
  for (const m of html.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)) {
    const data = JSON.parse(m[1]);
    const list = [data, ...(data['@graph'] || [])].find((d) => d['@type'] === 'BreadcrumbList');
    if (list) return list.itemListElement.map((i: { name: string; item: string }) => [i.name, i.item.slice(SITE_ORIGIN.length)]);
  }
  return [];
}
/** The visible trail equals the JSON-LD one: same names, same links (the current page unlinked). */
function expectTrailsMatch(html: string) {
  const ld = ldTrail(html);
  const seen = visibleTrail(html);
  expect(ld.length).toBeGreaterThan(1);
  expect(seen.map(([n]) => unesc(n))).toEqual(ld.map(([n]) => n));
  expect(seen.slice(0, -1).map(([, h]) => h)).toEqual(ld.slice(0, -1).map(([, p]) => p));
  expect(seen.at(-1)![1]).toBeNull();
}

describe('the footer', () => {
  const links = FOOTER_GROUPS.flatMap((g) => g.links);

  it('groups its links: Explore, Build, Take part, About', () => {
    expect(FOOTER_GROUPS.map((g) => g.title)).toEqual(['Explore', 'Build', 'Take part', 'About']);
  });

  it('links every page in the sitemap, so any page is reachable from any page', () => {
    const linked = new Set(links.map(([, href]) => href.split('#')[0]));
    for (const p of sitePaths) expect(linked, p).toContain(p);
  });

  it('has no dead links: each page exists and each #anchor is an id on that page', () => {
    for (const [label, href] of links) {
      if (/^https?:/.test(href)) continue;
      const [path, anchor] = href.split('#');
      expect(sitePaths, `${label} ${href}`).toContain(path);
      if (anchor) expect(read(TEMPLATE_OF[path]), `${label} ${href}`).toContain(`id="${anchor}"`);
    }
  });

  it('is a labelled nav with a heading and a list per group', () => {
    const html = footerHtml();
    expect(html).toMatch(/^<footer class="site-footer">/);
    expect(html).toContain('<nav class="site-footer__nav" aria-label="Site">');
    for (const g of FOOTER_GROUPS) expect(html).toContain(`>${g.title}</h2>`);
    for (const [label, href] of links) expect(html).toContain(`<a href="${href}">${label.replace(/&/g, '&amp;')}</a>`);
  });

  it('uses plain words: no em-dashes, no "catalog"', () => {
    const text = footerHtml().replace(/<[^>]+>/g, ' ');
    expect(text).not.toContain('—');
    expect(text.toLowerCase()).not.toContain('catalog');
  });

  it('clears the phone home indicator in the installed app, and stacks in two columns on phones', () => {
    const tokens = read('scripts/shared-chrome.mjs');
    expect(tokens).toMatch(/\.site-footer \{[^}]*env\(safe-area-inset-bottom\)/);
    expect(tokens).toMatch(/\.site-footer__nav \{[^}]*repeat\(4, minmax\(0, 1fr\)\)/);
    expect(tokens).toMatch(/@media \(max-width: 760px\) \{[^}]*\.site-footer__nav \{[^}]*repeat\(2, minmax\(0, 1fr\)\)/);
  });

  it('is the one footer on every page template, which never hand-rolls its own', () => {
    expect(FOOTER).toBe(footerHtml());
    for (const t of templates) {
      expect(read(t), t).toContain('<!-- FOOTER -->');
      expect(read(t), t).not.toMatch(/<footer\b/);
    }
  });
});

describe('breadcrumbs', () => {
  const trail: Array<[string, string]> = [['All layers', '/layers'], ['Water', '/layers#water'], ['Rivers & canals', '/view/rivers']];

  it('the JSON-LD helper and the visible trail are built from the same list', () => {
    expect(crumbs(...trail)).toEqual(breadcrumbList(trail));
    const html = breadcrumbsHtml(trail);
    expect(html).toMatch(/^<nav class="crumbs" aria-label="Breadcrumb"><ol>/);
    expect(visibleTrail(html)).toEqual([['Home', '/'], ['All layers', '/layers'], ['Water', '/layers#water'], ['Rivers &amp; canals', null]]);
    expect(trailOf({ '@graph': [breadcrumbList(trail), { '@type': 'WebPage' }] })).toEqual(trail);
    expect(trailOf(breadcrumbList(trail))).toEqual(trail);
    expect(trailOf({ '@type': 'WebPage' })).toEqual([]);
  });

  it('none on the home page; the header carries the trail on every other page', () => {
    expect(breadcrumbsHtml([])).toBe('');
    expect(renderNav('home')).not.toContain('class="crumbs');
    expect(renderNav('about', { trail: [['About', '/about']] })).toMatch(/<\/header>\s*<nav class="crumbs" aria-label="Breadcrumb">/);
  });

  it('a layer: Home / All layers / its theme / the layer; no theme crumb when the theme is unknown', () => {
    expect(layerTrail({ id: 'soil', category: 'agriculture' }, 'Soil health', { agriculture: 'Agriculture & land use' })).toEqual([
      ['All layers', '/layers'], ['Agriculture & land use', '/layers#agriculture'], ['Soil health', '/view/soil'],
    ]);
    expect(layerTrail({ id: 'x', category: 'nope' }, 'X', {})).toEqual([['All layers', '/layers'], ['X', '/view/x']]);
  });

  it('/view/<id>: the crawlable article shows the same trail as its BreadcrumbList', () => {
    const layer = { id: 'gs_wildlife', level: 'wildlife', category: 'environment', source: 'GatiShakti', rows: 10 } as never;
    const cats = { environment: 'Environment' };
    const ds = buildViewDataset(layer, undefined, SITE_ORIGIN, null, cats);
    const html = `<script type="application/ld+json">${JSON.stringify(ds.breadcrumbJsonLd)}</script>` +
      buildViewContent(layer, undefined, SITE_ORIGIN, null, cats);
    expectTrailsMatch(html);
    expect(ldTrail(html)[2]).toEqual(['Environment', '/layers#environment']);
  });

  it('/c/<id>: Home / All layers / Community / the layer, in the page and its JSON-LD', () => {
    const submission = {
      id: 'abc', created_at: '2026-01-01', name: 'Lakes of a town', description: null, category: 'water',
      license: 'CC0-1.0', attribution: 'x', source_url: 'https://x', is_original: 0, data_year: null,
      format: 'geojson', bytes: 10, feature_count: 1, geometry_types: 'Point', r2_key: 'community/abc/a.geojson',
    };
    const html = renderViewPage({ submission: submission as never, ratingsCount: 0 });
    expectTrailsMatch(html);
    expect(ldTrail(html)).toEqual([['Home', '/'], ['All layers', '/layers'], ['Community', '/layers#community'], ['Lakes of a town', '/c/abc']]);
    // An embed is the bare map card: no header, no trail.
    expect(renderViewPage({ submission: submission as never, ratingsCount: 0, embed: true })).not.toContain('aria-label="Breadcrumb"');
  });

  it('/releases and /releases/<dataset>: the trail the JSON-LD declares', () => {
    const index = { releases: [{ dataset: 'cw', code: 'bharatlas-cw-2026.11', title: 'Crosswalk', released: '2026-11-01', files: [] }] };
    expectTrailsMatch(renderReleasesIndex(index));
    const html = renderReleaseDataset(index, 'cw');
    expectTrailsMatch(html);
    expect(ldTrail(html)).toEqual([['Home', '/'], ['Releases', '/releases'], ['Crosswalk', '/releases/cw']]);
  });

  // The built pages (prerender runs before vitest in `npm run build` and `npm test`).
  const built = ['layers', 'about', 'docs', 'mcp', 'preview', 'privacy', 'terms', 'design', 'take-part'].filter((p) => existsSync(resolve(web, `${p}.html`)));
  it.each(built)('/%s shows the trail its JSON-LD declares', (p) => {
    const html = read(`${p}.html`);
    expectTrailsMatch(html);
    expect(html).toContain('<footer class="site-footer">');
  });

  // Owner, 2026-12-05: Add a map is one of the ways to take part, as the header button says.
  it('/preview sits under Take part', () => {
    if (!existsSync(resolve(web, 'preview.html'))) return;
    expect(ldTrail(read('preview.html'))).toEqual([['Home', '/'], ['Take part', '/take-part'], ['Add a map', '/preview']]);
  });

  it('the home page has neither trail nor BreadcrumbList', () => {
    if (!existsSync(resolve(web, 'index.html'))) return;
    expect(visibleTrail(read('index.html'))).toEqual([]);
  });
});
