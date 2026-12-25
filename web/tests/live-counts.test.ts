// @vitest-environment happy-dom
// The home line "N layers · X downloads · Y API queries · updated …": the live
// refresh replaces the download total only, and the search's match line never
// replaces the idle line (it hides it), so live counts survive a search.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { refreshLiveCounts } from '../src/live-counts';

const read = (f: string) => readFileSync(resolve(__dirname, '..', f), 'utf8');

afterEach(() => vi.unstubAllGlobals());

describe('live download total on the home line', () => {
  it('replaces the download total and keeps the API queries', async () => {
    document.body.innerHTML =
      '<p id="search-meta"><span id="search-meta-idle"><span class="search-meta__layers">168 layers</span>' +
      '<span id="dl-total"> · <span class="search-meta__count">39k</span> downloads</span>' +
      '<span id="api-total"> · <span class="search-meta__count">1.5k</span> API queries</span></span></p>';
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ _total: 123456 }))));
    refreshLiveCounts();
    await new Promise((r) => setTimeout(r, 0));
    await new Promise((r) => setTimeout(r, 0));
    const text = document.getElementById('search-meta')!.textContent!;
    expect(document.getElementById('dl-total')!.textContent).toMatch(/123k|1\.2L|123,456|123\.5k/);
    expect(text).toContain('1.5k API queries');
  });

  it('the prerendered API suffix sits in its own slot, outside #dl-total', () => {
    expect(read('index.template.html')).toMatch(/<span id="dl-total"><!-- DOWNLOAD_TOTAL --><\/span><span id="api-total"><!-- API_TOTAL --><\/span>/);
  });
});

describe('the search match line', () => {
  it('has its own slot; the idle line is hidden, never swapped out and restored', () => {
    expect(read('index.template.html')).toMatch(/<span id="search-meta-idle">[\s\S]*<\/span><span id="search-meta-match" hidden><\/span><\/p>/);
    const main = read('src/main.ts');
    expect(main).not.toMatch(/idleMeta/);
    expect(main).toMatch(/searchMatch\.innerHTML = matchSummaryHtml\(/);
  });
});

// Owner, 2026-12-10: /docs's "N downloads so far." matches home: the compact format (53.3k, not
// 53,342), baked into its own slot and patched live with the same total and formatter.
describe('live download total on /docs', () => {
  it('replaces the /docs total with the live one, formatted as the home line formats it', async () => {
    vi.resetModules();
    const { refreshLiveCounts: refresh } = await import('../src/live-counts');
    const { fmtCount } = await import('../../shared/format.mjs');
    document.body.innerHTML = '<p>Whole layers. <span id="docs-dl-total">41.2k</span> downloads so far.</p>';
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ _total: 53342 }))));
    refresh();
    await new Promise((r) => setTimeout(r, 0));
    await new Promise((r) => setTimeout(r, 0));
    expect(document.getElementById('docs-dl-total')!.textContent).toBe(fmtCount(53342));
    expect(document.body.textContent).toBe('Whole layers. 53.3k downloads so far.');
  });

  it('the baked line uses the compact format in its own slot, and /docs loads the live refresh', () => {
    const prerender = read('scripts/prerender.mjs');
    expect(prerender).toMatch(/DOCS_DOWNLOADS: [^\n]*<span id="docs-dl-total">\$\{fmtCount\(docs\.downloads\)\}<\/span> downloads so far\./);
    expect(prerender).not.toMatch(/fmtInt\(docs\.downloads\)/);
    expect(read('src/docs-redirect.ts')).toMatch(/refreshLiveCounts\(\)/);
  });
});
