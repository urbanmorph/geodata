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

describe('per-format counts on /layers rows', () => {
  it("patches a row's own links, not its compare-sources links (those are other layers)", async () => {
    vi.resetModules();
    const { patchDownloadCounts } = await import('../src/live-counts');
    document.body.innerHTML =
      '<section class="row" data-id="a"><p class="row__downloads"><span class="dl-inline"><a href="/x" download data-fmt="parquet">parquet</a><span class="size">1 KB</span></span></p>' +
      '<details class="alt"><span class="links"><a href="/y" download data-fmt="parquet">parquet</a><span class="dot">·</span><a href="/z" download data-fmt="kml">kml</a></span></details></section>';
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ a: { parquet: 7, kml: 3 } }))));
    await patchDownloadCounts(document.querySelector<HTMLElement>('.row')!);
    expect(document.querySelector('.row__downloads .count')!.textContent).toBe('7');
    expect(document.querySelector('.alt .count')).toBeNull();
  });
});

describe('a failed counts fetch', () => {
  it('is not kept for the page: the next row that loads its links tries again', async () => {
    vi.resetModules();
    const { patchDownloadCounts } = await import('../src/live-counts');
    const row = () => {
      document.body.innerHTML = '<section class="row" data-id="a"><p><a href="/x" download data-fmt="parquet">parquet</a><span class="size">1 KB</span></p></section>';
      return document.querySelector<HTMLElement>('.row')!;
    };
    const fetchMock = vi.fn()
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(new Response('', { status: 503 }))
      .mockResolvedValue(new Response(JSON.stringify({ a: { parquet: 7 } })));
    vi.stubGlobal('fetch', fetchMock);
    await patchDownloadCounts(row());
    expect(document.querySelector('.count')).toBeNull();
    await patchDownloadCounts(row());
    expect(document.querySelector('.count')).toBeNull();
    await patchDownloadCounts(row());
    expect(document.querySelector('.count')!.textContent).toBe('7');
    await patchDownloadCounts(row());
    expect(fetchMock).toHaveBeenCalledTimes(3);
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

// Owner, 2026-12-10: home and /layers must show the same total, rounded the same way. Both now take the live
// total and the one shared formatter (fmtCount), so they can't drift apart between deploys.
describe('live download total on /layers', () => {
  it('replaces the usage block total with the live one, formatted as the home line formats it', async () => {
    vi.resetModules();
    const { refreshLiveCounts: refresh } = await import('../src/live-counts');
    const { fmtCount } = await import('../../shared/format.mjs');
    document.body.innerHTML =
      '<ul class="usage-block"><li class="usage-block__item usage-block__item--downloads"><strong>41.2k</strong> <span>downloads</span></li>' +
      '<li class="usage-block__item usage-block__item--api"><strong>22.9k</strong> <span>API queries</span></li></ul>';
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ _total: 53342 }))));
    refresh();
    await new Promise((r) => setTimeout(r, 0));
    await new Promise((r) => setTimeout(r, 0));
    const dl = document.querySelector('.usage-block__item--downloads strong')!.textContent;
    expect(dl).toBe(fmtCount(53342));
    expect(dl).toBe('53.3k');
    expect(document.querySelector('.usage-block__item--api strong')!.textContent).toBe('22.9k');
  });
});

// Owner, 2026-12-10: /docs's "N downloads so far." matches home and /layers: the compact format (53.3k, not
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
