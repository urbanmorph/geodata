// Proof of use beyond downloads (owner, 2026-11-17): count API and MCP calls
// that name a layer, show them with downloads on the layer page. Honest
// numbers: crawlers and our own smoke test don't count; downloads made from
// the map page now go through the counter like the /layers rows.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { usageChannel, incrementApiUse, shapeUsage, usageLine, endpointUsageId, countedHost, countApiUse, API_USES_PER_DAY } from '../functions/lib/usage';
import { availableDownloads } from '../src/format-hints';

const read = (f: string) => readFileSync(resolve(__dirname, '..', f), 'utf8');

describe('usageChannel', () => {
  it('the bharatlas MCP is "mcp"; browsers, curl and scripts are "api"', () => {
    expect(usageChannel('bharatlas-mcp/1.6.0')).toBe('mcp');
    expect(usageChannel('Mozilla/5.0 (Macintosh)')).toBe('api');
    expect(usageChannel('curl/8.4.0')).toBe('api');
    expect(usageChannel(null)).toBe('api');
  });
  it('crawlers and our own smoke test are not counted', () => {
    expect(usageChannel('Mozilla/5.0 (compatible; Googlebot/2.1)')).toBeNull();
    expect(usageChannel('GPTBot/1.1')).toBeNull();
    expect(usageChannel('bharatlas-mcp-test')).toBeNull();
  });
  it('headless browsers that scrape with a browser-like name are not counted (yellide, 21 Nov)', () => {
    expect(usageChannel('Lightpanda/1.0')).toBeNull();
    expect(usageChannel('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/131.0.0.0 Safari/537.36')).toBeNull();
  });
});

describe('only the live site counts (owner, 2026-11-22)', () => {
  it('bharatlas.com and the production pages.dev address count', () => {
    expect(countedHost(new URL('https://bharatlas.com/api/v1/layers/x'))).toBe(true);
    expect(countedHost(new URL('https://geodata-3ij.pages.dev/api/v1/layers/x'))).toBe(true);
  });
  it('preview deploys and local dev do not', () => {
    expect(countedHost(new URL('https://perf-point-profiles.geodata-3ij.pages.dev/api/v1/ground'))).toBe(false);
    expect(countedHost(new URL('https://a1b2c3d4.geodata-3ij.pages.dev/x'))).toBe(false);
    expect(countedHost(new URL('http://localhost:8788/x'))).toBe(false);
    expect(countedHost(new URL('http://127.0.0.1:8788/x'))).toBe(false);
  });
  const ctxAt = (url: string) => {
    const waited: Promise<unknown>[] = [];
    const db = { prepare: () => ({ bind: () => ({}) }), batch: async () => [] } as never;
    return { waited, ctx: { request: new Request(url, { headers: { 'user-agent': 'curl/8' } }), env: { DB: db }, waitUntil: (p: Promise<unknown>) => waited.push(p) } };
  };
  it('countApiUse writes nothing on a preview', () => {
    const { ctx, waited } = ctxAt('https://feat-x.geodata-3ij.pages.dev/api/v1/nearby');
    countApiUse(ctx, 'lgd_states');
    expect(waited).toHaveLength(0);
  });
  it('countApiUse counts on the live site', () => {
    const { ctx, waited } = ctxAt('https://bharatlas.com/api/v1/nearby');
    countApiUse(ctx, 'lgd_states');
    expect(waited).toHaveLength(1);
  });
  it('/api/dl skips the counter off the live site', () => {
    expect(read('functions/api/dl/[[path]].ts')).toMatch(/isCountedRequest\(ctx\.request\)/);
  });
});

describe('countApiUse: each client counts at most API_USES_PER_DAY a day on one layer (audit 2026-12-12)', () => {
  // The 120/min API limit alone let one script add ~172k "API queries" a day to a layer's
  // public count. Past the cap the call is still answered; only the counting stops.
  const live = (allowed: boolean) => {
    const runs: { sql: string; args: unknown[] }[] = [];
    const batches: unknown[] = [];
    const waited: Promise<unknown>[] = [];
    const db = {
      prepare: (sql: string) => ({ bind: (...args: unknown[]) => ({ sql, args, run: async () => { runs.push({ sql, args }); return { meta: { changes: allowed ? 1 : 0 } }; } }) }),
      batch: async (stmts: unknown[]) => { batches.push(stmts); return []; },
    };
    const request = new Request('https://bharatlas.com/api/v1/layers/lgd_states/query', { headers: { 'user-agent': 'curl/8', 'cf-connecting-ip': '203.0.113.9' } });
    const ctx = { request, env: { DB: db as never }, waitUntil: (p: Promise<unknown>) => waited.push(p) };
    return { ctx, runs, batches, waited };
  };
  it('takes one from the client\'s daily allowance for that layer, then counts', async () => {
    const { ctx, runs, batches, waited } = live(true);
    countApiUse(ctx, 'lgd_states');
    await Promise.all(waited);
    expect(runs).toHaveLength(1);
    expect(runs[0].sql).toMatch(/INSERT INTO rate_limits/);
    expect(String(runs[0].args[0])).toMatch(/^use:lgd_states:[0-9a-f]{64}$/);
    expect(runs[0].args.at(-1)).toBe(API_USES_PER_DAY);
    expect(batches).toHaveLength(1);
  });
  it('past the allowance the call is not counted', async () => {
    const { ctx, batches, waited } = live(false);
    countApiUse(ctx, 'lgd_states');
    await Promise.all(waited);
    expect(batches).toHaveLength(0);
  });
  it('the cap stays far above one person\'s or agent\'s day and far below the 120/min limit\'s 172,800', () => {
    expect(API_USES_PER_DAY).toBeGreaterThanOrEqual(500);
    expect(API_USES_PER_DAY).toBeLessThan(120 * 60 * 24 / 100);
  });
});

describe('the live-site counters', () => {
  it('/api/dl still skips the counter off the live site', () => {
    expect(read('functions/api/dl/[[path]].ts')).toMatch(/isCountedRequest\(ctx\.request\)/);
  });
});

describe('incrementApiUse', () => {
  // Both counters in one round trip: the running total (layer-page line) and a
  // UTC-day row, so ops can show the last 30 days. No caller data in either.
  const fakeDb = () => {
    const batches: { sql: string; args: unknown[] }[][] = [];
    const db = {
      prepare: (sql: string) => ({ bind: (...args: unknown[]) => ({ sql, args }) }),
      batch: async (stmts: { sql: string; args: unknown[] }[]) => { batches.push(stmts); return []; },
    };
    return { db, batches };
  };
  it('upserts the running total and the day row in one batch', async () => {
    const { db, batches } = fakeDb();
    await incrementApiUse(db as never, 'lgd_states', 'mcp', new Date('2026-11-18T23:59:59Z'));
    expect(batches).toHaveLength(1);
    const [total, daily] = batches[0];
    expect(total.sql).toMatch(/INSERT INTO api_usage[\s\S]*ON CONFLICT\(layer_id, channel\)[\s\S]*count = count \+ 1/);
    expect(total.args.slice(0, 2)).toEqual(['lgd_states', 'mcp']);
    expect(daily.sql).toMatch(/INSERT INTO api_usage_daily[\s\S]*ON CONFLICT\(day, layer_id, channel\)[\s\S]*count = count \+ 1/);
    expect(daily.args).toEqual(['2026-11-18', 'lgd_states', 'mcp']);
  });
  it('the day is the UTC date', async () => {
    const { db, batches } = fakeDb();
    await incrementApiUse(db as never, 'x', 'api', new Date('2026-11-19T02:00:00+05:30'));
    expect(batches[0][1].args[0]).toBe('2026-11-18');
  });
});

describe('shapeUsage: the point lookups (plan F13)', () => {
  // /api/v1/ground and /api/v1/surface name no layer: they count under their
  // endpoint (endpoint:ground, endpoint:surface), listed apart from the layers.
  it('endpoint rows go to `endpoints`, not `layers`, and count in the totals', () => {
    const out = shapeUsage([], [
      { layer_id: 'endpoint:ground', channel: 'mcp', count: 4 },
      { layer_id: 'endpoint:surface', channel: 'api', count: 2 },
      { layer_id: 'a', channel: 'api', count: 1 },
    ]);
    expect(out.layers).toEqual({ a: { downloads: 0, api: 1, mcp: 0 } });
    expect(out.endpoints).toEqual({ ground: { api: 0, mcp: 4 }, surface: { api: 2, mcp: 0 } });
    expect(out.total).toEqual({ downloads: 0, api: 3, mcp: 4 });
  });
  it('the usage id of an endpoint', () => {
    expect(endpointUsageId('ground')).toBe('endpoint:ground');
  });
});

describe('shapeUsage', () => {
  it('per layer: downloads, api, mcp; and the totals', () => {
    const out = shapeUsage(
      [{ layer_id: 'a', count: 5 }, { layer_id: 'b', count: 2 }],
      [{ layer_id: 'a', channel: 'api', count: 7 }, { layer_id: 'a', channel: 'mcp', count: 3 }],
    );
    expect(out.layers.a).toEqual({ downloads: 5, api: 7, mcp: 3 });
    expect(out.layers.b).toEqual({ downloads: 2, api: 0, mcp: 0 });
    expect(out.total).toEqual({ downloads: 7, api: 7, mcp: 3 });
  });
});

describe('usageLine', () => {
  it('downloads, then API queries with the MCP share, short numbers', () => {
    expect(usageLine({ downloads: 1234, api: 3400, mcp: 900 })).toBe('1.2k downloads · 4.3k API queries (900 via MCP)');
    expect(usageLine({ downloads: 1, api: 0, mcp: 0 })).toBe('1 download');
    expect(usageLine({ downloads: 0, api: 2, mcp: 0 })).toBe('2 API queries');
    expect(usageLine({ downloads: 0, api: 0, mcp: 0 })).toBe('');
  });
});

describe('the API counts calls that name a layer', () => {
  const route = (f: string) => read(`functions/api/v1/${f}`);
  for (const f of ['layers/[id].ts', 'layers/[id]/query.ts', 'layers/[id]/schema.ts', 'layers/[id]/counts.ts', 'nearby.ts']) {
    it(f, () => expect(route(f)).toMatch(/countApiUse\(ctx, /));
  }
  it('/api/v1/usage serves the counts', () => {
    expect(route('usage.ts')).toMatch(/shapeUsage\(/);
  });
  it('the table exists', () => {
    expect(read('migrations/0017_api_usage.sql')).toMatch(/CREATE TABLE IF NOT EXISTS api_usage[\s\S]*PRIMARY KEY \(layer_id, channel\)/);
  });
});

describe('downloads from the map page are counted', () => {
  it('data files go through /api/dl; map tiles stay direct', () => {
    const d = availableDownloads({
      parquet: { url: 'https://pub-x.r2.dev/admin/s.parquet', bytes: 1 },
      pmtiles: { url: 'https://pub-x.r2.dev/admin/s.pmtiles', bytes: 1 },
    });
    expect(d.find((x) => x.fmt === 'parquet')?.url).toBe('/api/dl/admin/s.parquet');
    expect(d.find((x) => x.fmt === 'pmtiles')?.url).toBe('https://pub-x.r2.dev/admin/s.pmtiles');
  });
});
