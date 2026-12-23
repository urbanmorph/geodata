import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { searchTerm, recordSearch, SEARCH_TERMS_RETENTION_SQL } from '../functions/lib/search-terms';
import { sqliteD1 } from './helpers/sqlite-d1';

describe('searchTerm: what is kept of a query', () => {
  it('lowercases, trims and collapses spaces', () => {
    expect(searchTerm('  Zilla   Panchayat ')).toBe('zilla panchayat');
  });
  it('keeps place words and pincodes', () => {
    expect(searchTerm('ward 9 ahmedabad')).toBe('ward 9 ahmedabad');
    expect(searchTerm('560001')).toBe('560001');
  });
  it('keeps nothing that looks like an email or a phone number', () => {
    expect(searchTerm('me@example.org wards')).toBeNull();
    expect(searchTerm('call 9876543210')).toBeNull();
    expect(searchTerm('+91 98765 43210')).toBeNull();
    expect(searchTerm('98450.12345')).toBeNull();
  });
  it('keeps no coordinate', () => {
    expect(searchTerm('12.97, 77.59')).toBeNull();
    expect(searchTerm('ward at 12.9716 77.5946')).toBeNull();
  });
  it('keeps no map link and no address with a house number', () => {
    for (const q of ['30.5294\u00b0 n, 79.0832\u00b0 e', 'https://maps.app.goo.gl/abc', '12/4 some street', 'b-204 rose apartments', '#45 temple road',
      'flat 12 green towers pune', '8 main road near the park', '12 mg road', 'mg road 12', '204 rose apartments']) expect(searchTerm(q), q).toBeNull();
  });
  it('keeps the numbers a map search has: wards, sectors, pincodes, highways, years', () => {
    for (const q of ['ward 50 hyderabad', 'ward no 12 navi mumbai maharashtra', 'sector 46 gurugram', 'nh 44', 'nh 44 in karnataka state', 'nh 753l map', 'crz 2019 gujarat', 'census 2011 villages of kerala',
      'jaipur rajasthan pin 302020', 'lgd code 110218', 'padumpur-ii, west bengal']) expect(searchTerm(q), q).toBe(q);
  });
  it('keeps nothing empty, and cuts a long query to 80 characters', () => {
    expect(searchTerm('   ')).toBeNull();
    expect(searchTerm('a'.repeat(200))).toHaveLength(80);
  });
});

type Call = { sql: string; args: unknown[] };
function fakeCtx(url: string, ua = 'Mozilla/5.0') {
  const calls: Call[] = [];
  const waits: Promise<unknown>[] = [];
  const db = {
    prepare: (sql: string) => ({ bind: (...args: unknown[]) => ({ run: async () => { calls.push({ sql, args }); return { meta: { changes: 1 } }; } }) }),
  };
  const ctx = {
    request: new Request(url, { headers: { 'user-agent': ua } }),
    env: { DB: db as unknown as D1Database },
    waitUntil: (p: Promise<unknown>) => { waits.push(p); },
  };
  return { ctx, calls, waits };
}

describe('recordSearch: one row per day, surface and term', () => {
  it('counts a search on the live site by day, surface and term, with its result count', async () => {
    const { ctx, calls, waits } = fakeCtx('https://bharatlas.com/api/v1/layers?q=x');
    recordSearch(ctx, 'Zilla Panchayat', 1, 'api', new Date('2026-12-11T10:00:00Z'));
    await Promise.all(waits);
    expect(calls).toHaveLength(2);
    expect(calls[0].sql).toMatch(/INSERT INTO rate_limits/);   // each caller held to 300 a day
    expect(calls[1].sql).toMatch(/INSERT INTO search_terms/);
    expect(calls[1].sql).toMatch(/ON CONFLICT\(day, surface, term\)/);
    expect(calls[1].args).toEqual(['2026-12-11', 'api', 'zilla panchayat', 1, 0, 0]);
  });
  it('writes nothing for a preview, a crawler or a term it would not keep', async () => {
    for (const [url, ua, q] of [
      ['https://feat-x.geodata-3ij.pages.dev/api/v1/layers', 'Mozilla/5.0', 'wards'],
      ['https://bharatlas.com/api/v1/layers', 'Googlebot/2.1', 'wards'],
      ['https://bharatlas.com/api/v1/layers', 'Mozilla/5.0', 'me@example.org'],
    ]) {
      const { ctx, calls, waits } = fakeCtx(url, ua);
      recordSearch(ctx, q, 0, 'api');
      await Promise.all(waits);
      expect(calls).toHaveLength(0);
    }
  });
});

describe('retention', () => {
  it('deletes terms older than 90 days (the hourly CI housekeeping runs this)', () => {
    expect(SEARCH_TERMS_RETENTION_SQL).toBe("DELETE FROM search_terms WHERE day < date('now', '-90 days')");
  });
  it('the CI housekeeping runs that statement', () => {
    const ci = readFileSync(resolve(__dirname, '../../.github/workflows/ci.yml'), 'utf8');
    // The workflow writes each ' as '\'' inside its single-quoted shell string.
    expect(ci.replaceAll("'\\''", "'")).toContain(`{"sql":"${SEARCH_TERMS_RETENTION_SQL}"}`);
  });
});

describe('POST /api/search-terms: the site search box reports a settled search', async () => {
  const { onRequestPost } = await import('../functions/api/search-terms');
  const { __resetLayerIndexForTest } = await import('../functions/lib/search-terms');
  // /layer-index.json as the prerender writes it: a row's primary (p) and body (b) haystacks and the layers it holds (n).
  const INDEX = [
    { i: 'district', p: 'districts district zilla', b: 'districts of india lgd', t: 'Districts', s: '', h: '/view/lgd_districts', n: 3 },
    { i: 'wards_bbmp', p: 'bengaluru wards ward municipal', b: 'bbmp wards', t: 'Bengaluru wards', s: '', h: '/view/wards_bbmp' },
    { i: 'rivers', p: 'rivers river', b: 'rivers of india', t: 'Rivers', s: '', h: '/view/rivers' },
  ];
  const assets = (index: unknown) => ({ fetch: async (u: string) => (new URL(u).pathname === '/layer-index.json' && index
    ? new Response(JSON.stringify(index), { headers: { 'content-type': 'application/json' } })
    : new Response('<html>', { headers: { 'content-type': 'text/html' } })) });
  async function post(body: string, origin: string | null, opts: { db?: ReturnType<typeof sqliteD1>; index?: unknown } = {}) {
    __resetLayerIndexForTest();
    const db = opts.db ?? sqliteD1();
    const waits: Promise<unknown>[] = [];
    const headers: Record<string, string> = { 'user-agent': 'Mozilla/5.0', 'content-type': 'application/json' };
    if (origin) headers.origin = origin;
    const request = new Request('https://bharatlas.com/api/search-terms', { method: 'POST', headers, body });
    const res = await (onRequestPost as any)({ request, env: { DB: db, IP_SALT: 's', ASSETS: assets('index' in opts ? opts.index : INDEX) },
      waitUntil: (p: Promise<unknown>) => waits.push(p) });
    await Promise.all(waits);
    const terms = db.raw.prepare('SELECT surface, term, searches, results FROM search_terms ORDER BY term').all();
    return { status: res.status, terms: terms.map((r) => ({ ...r })), db };
  }
  it('counts a search from the site, with the layers the server finds for it', async () => {
    const r = await post('{"q":"Zilla","n":41}', 'https://bharatlas.com');
    expect(r.status).toBe(204);
    expect(r.terms).toEqual([{ surface: 'site', term: 'zilla', searches: 1, results: 3 }]);
  });
  it('counts an answer and an opened result, never more than the searches, and no search twice', async () => {
    const db = sqliteD1();
    const say = (b: object) => post(JSON.stringify({ q: 'Zilla', ...b }), 'https://bharatlas.com', { db });
    const row = () => ({ ...(db.raw.prepare('SELECT searches, results, answered, opened FROM search_terms').get() as object) });
    await say({ again: 1, opened: 1 });
    expect(row()).toEqual({});
    await say({ answered: 1 });
    expect(row()).toEqual({ searches: 1, results: 3, answered: 1, opened: 0 });
    await say({ again: 1, opened: 1 });
    await say({ again: 1, opened: 1, answered: 1 });
    await say({ again: 1, opened: 'yes' });
    expect(row()).toEqual({ searches: 1, results: 3, answered: 1, opened: 1 });
  });
  it('a forged n:0 for a term that matches stores the real count (the page\'s n is ignored)', async () => {
    expect((await post('{"q":"ward","n":0}', 'https://bharatlas.com')).terms)
      .toEqual([{ surface: 'site', term: 'ward', searches: 1, results: 1 }]);
    expect((await post('{"q":"river"}', 'https://bharatlas.com')).terms[0].results).toBe(1);
  });
  it('a term that finds nothing is stored as 0, however large the n sent', async () => {
    expect((await post('{"q":"spaceports","n":99}', 'https://bharatlas.com')).terms[0].results).toBe(0);
  });
  it('keeps the latest count, not the fewest (a smaller index after a deploy, then a larger one)', async () => {
    const { db } = await post('{"q":"rivers"}', 'https://bharatlas.com');
    await post('{"q":"rivers"}', 'https://bharatlas.com', { db, index: [] });
    const r = await post('{"q":"rivers"}', 'https://bharatlas.com', { db });
    expect(r.terms).toEqual([{ surface: 'site', term: 'rivers', searches: 3, results: 1 }]);
  });
  it('without a layer index (a broken deploy) nothing is stored rather than a guess', async () => {
    expect((await post('{"q":"rivers","n":4}', 'https://bharatlas.com', { index: null })).terms).toEqual([]);
  });
  it('ignores another origin, bad JSON, and a caller over its daily allowance', async () => {
    expect((await post('{"q":"wards","n":1}', 'https://example.org')).terms).toEqual([]);
    expect((await post('{"q":"wards","n":1}', null)).terms).toEqual([]);
    expect((await post('not json', 'https://bharatlas.com')).terms).toEqual([]);
    const db = sqliteD1();
    for (let i = 0; i < 300; i++) await post(`{"q":"term ${i}"}`, 'https://bharatlas.com', { db });
    expect((await post('{"q":"wards"}', 'https://bharatlas.com', { db })).terms.some((t) => t.term === 'wards')).toBe(false);
  });
});

describe('list_layers counts a search once, on its first page (audit 2026-12-12)', () => {
  // Paging through results (offset > 0) is the same search: counting every page skewed
  // the searches and zero-result tallies.
  const CATALOG = { categories: { boundaries: 'Boundaries' }, level_meta: {}, levels: {},
    layers: [{ id: 'lgd_states', level: 'state', category: 'boundaries', source: 'LGD', rows: 36, provenance: 'curated', title: 'States' }] };
  const assets = { fetch: async (u: string) => (new URL(u).pathname === '/catalog.json' ? new Response(JSON.stringify(CATALOG)) : new Response('', { status: 404 })) };
  async function search(query: string) {
    const { onRequestGet } = await import('../functions/api/v1/layers/index');
    const { __resetCatalogForTest } = await import('../functions/lib/catalog-loader');
    __resetCatalogForTest();
    const { ctx, calls, waits } = fakeCtx(`https://bharatlas.com/api/v1/layers?${query}`);
    await onRequestGet({ ...ctx, env: { ...ctx.env, ASSETS: assets }, params: {} } as never);
    await Promise.all(waits);
    return calls.filter((c) => /search_terms/.test(c.sql));
  }
  it('the first page counts', async () => {
    expect(await search('q=states')).toHaveLength(1);
    expect(await search('q=states&offset=0')).toHaveLength(1);
  });
  it('a later page does not', async () => {
    expect(await search('q=states&offset=20')).toHaveLength(0);
  });
});
