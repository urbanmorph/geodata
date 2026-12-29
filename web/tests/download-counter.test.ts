// The download counter used to guess a file's layer from a few key shapes and
// recognised 40 of the 522 files on offer (every .shp.zip, water/, postal/,
// reference/ and hyphenated ward folder was missed), while scanner hits like
// .php were counted. It now looks the file up in the catalog (owner, 2026-11-17).
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { classifyDownload } from '../functions/lib/r2-keys';
import { shapeDownloadCounts } from '../functions/lib/counters';
import { sqliteD1 } from './helpers/sqlite-d1';

const catalog = JSON.parse(readFileSync(resolve(__dirname, '../../catalog.json'), 'utf8'));
const FORMATS = ['parquet', 'geojson', 'kml', 'shapefile'] as const;
const keyOf = (url: string) => url.replace(/^https?:\/\/[^/]+\//, '');

describe('classifyDownload', () => {
  it('every download file in the catalog counts for its own layer and format', () => {
    const wrong: string[] = [];
    let n = 0;
    for (const l of catalog.layers) for (const f of FORMATS) {
      const url = l[f]?.url;
      if (!url || !/^https:\/\/(data\.bharatlas\.com|pub-[0-9a-f]+\.r2\.dev)\//.test(url)) continue; // the bucket, either address
      n++;
      const got = classifyDownload(keyOf(url), catalog);
      if (got?.layer_id !== l.id || got?.format !== f) wrong.push(`${keyOf(url)} -> ${JSON.stringify(got)}`);
    }
    expect(n).toBeGreaterThan(500);
    expect(wrong).toEqual([]);
  });
  it('shapefiles count as "shapefile", the name the pages read', () => {
    expect(classifyDownload('admin/states/LGD_States.shp.zip', catalog)).toEqual({ layer_id: 'lgd_states', state_code: '', format: 'shapefile' });
  });
  it('per-state extracts and other files of a baked community layer, which the catalog does not list, still count', () => {
    expect(classifyDownload('extracts/districts/29/districts_ka.parquet', catalog)).toEqual({ layer_id: 'lgd_districts', state_code: '29', format: 'parquet' });
    expect(classifyDownload('extracts/villages/07/villages_dl.shp.zip', catalog)).toEqual({ layer_id: 'lgd_villages', state_code: '07', format: 'shapefile' });
    const cat = { layers: [...catalog.layers, { id: 'c_Xa9Kp7nB' }] };
    expect(classifyDownload('community/Xa9Kp7nB/bike_lanes.csv', cat)).toEqual({ layer_id: 'c_Xa9Kp7nB', state_code: '', format: 'csv' });
    // an upload's own file, under its random folder
    expect(classifyDownload('community/Xa9Kp7nB/aB3_dE6-gH9jK2mN5pQ8sT/bike_lanes.csv', cat)).toEqual({ layer_id: 'c_Xa9Kp7nB', state_code: '', format: 'csv' });
  });
  it('made-up community ids and extract paths are not counted (no junk rows)', () => {
    for (const k of [
      'community/Xa9Kp7nB/bike_lanes.geojson', // not a layer
      'community/a/x.geojson', // not even a submission id
      'extracts/districts/99/x.parquet', // no such state
      'extracts/districts/123456/x.parquet',
      'extracts/districts/00/x.parquet',
      'extracts/widgets/29/x.parquet', // no lgd_widgets layer
    ]) expect(classifyDownload(k, catalog), k).toBeNull();
  });
  it('a rebaked, versioned parquet key counts for its layer (scripts/rebake_layer.py)', () => {
    const cat = { layers: [{ id: 'soi_states', parquet: { url: 'https://pub-x.r2.dev/admin/states/SOI_States.0a1b2c3d.parquet' } }] };
    expect(classifyDownload('admin/states/SOI_States.0a1b2c3d.parquet', cat)).toEqual({ layer_id: 'soi_states', state_code: '', format: 'parquet' });
  });
  it('anything else (scanner probes, unknown files) is not a download', () => {
    for (const k of ['admin/x.php', 'wp-login.php', 'community/abc/readme.md', 'admin/states/Nope.parquet', '']) {
      expect(classifyDownload(k, catalog), k).toBeNull();
    }
  });
  it('the download route classifies after the redirect, from the catalog', () => {
    const route = readFileSync(resolve(__dirname, '../functions/api/dl/[[path]].ts'), 'utf8');
    expect(route).toMatch(/waitUntil\([\s\S]*loadCatalog[\s\S]*classifyDownload/);
  });
});

describe('/api/dl/counts adds up every row for a layer and format', () => {
  it('per-state rows and the 29-day backfill rows sum instead of overwriting each other', () => {
    const out = shapeDownloadCounts([
      { layer_id: 'lgd_districts', format: 'parquet', count: 5 },
      { layer_id: 'lgd_districts', format: 'parquet', count: 3 },
      { layer_id: 'wris_dams', format: 'geojson', count: 7 },
    ]);
    expect(out).toEqual({ lgd_districts: { parquet: 8 }, wris_dams: { geojson: 7 }, _total: 15 });
  });
});

describe('the download route does not count crawlers', () => {
  it('a bot is redirected without a count; a person is counted', async () => {
    const { onRequestGet } = await import('../functions/api/dl/[[path]]');
    const run = async (ua: string) => {
      const waits: Promise<unknown>[] = [];
      const r = await onRequestGet({
        request: new Request('https://bharatlas.com/api/dl/admin/states/LGD_States.parquet', { headers: { 'user-agent': ua } }),
        params: { path: ['admin', 'states', 'LGD_States.parquet'] },
        // A catalog load that answers late, as on a loaded CI runner: it must finish inside this test,
        // or it lands in the shared catalog cache during the next one (an empty catalog counts nothing).
        env: { DB: {}, ASSETS: { fetch: () => new Promise((ok) => setTimeout(() => ok(new Response('{"layers":[]}')), 2)) } },
        waitUntil: (p: Promise<unknown>) => waits.push(p),
      } as never);
      expect(r.status).toBe(302);
      await Promise.all(waits);
      return waits.length;
    };
    expect(await run('Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)')).toBe(0);
    expect(await run('Mozilla/5.0 (Macintosh) Firefox/130')).toBe(1);
  });

  // Each request on a fresh isolate (the in-memory bucket reset) or the same one: the cap holds either way,
  // because the minute window is a row in D1 (rate_limits, key dl:<ip hash>), shared by every isolate and colo.
  const loop = async (n: number, opts: { freshIsolate: boolean; ip?: string; db?: ReturnType<typeof sqliteD1> }) => {
    const { onRequestGet } = await import('../functions/api/dl/[[path]]');
    const { __resetApiLimiterForTest } = await import('../functions/lib/api-ratelimit');
    __resetApiLimiterForTest();
    (await import('../functions/lib/catalog-loader')).__resetCatalogForTest();
    const cat = { layers: [{ id: 'lgd_states', parquet: { url: 'https://pub-x.r2.dev/admin/states/LGD_States.parquet' } }] };
    const db = opts.db ?? sqliteD1();
    for (let i = 0; i < n; i++) {
      if (opts.freshIsolate) __resetApiLimiterForTest();
      const waits: Promise<unknown>[] = [];
      const r = await onRequestGet({
        request: new Request('https://bharatlas.com/api/dl/admin/states/LGD_States.parquet', { headers: { 'user-agent': 'Firefox/130', 'cf-connecting-ip': opts.ip ?? '203.0.113.50' } }),
        params: { path: ['admin', 'states', 'LGD_States.parquet'] },
        env: { DB: db, ASSETS: { fetch: async () => new Response(JSON.stringify(cat)) } },
        waitUntil: (p: Promise<unknown>) => waits.push(p),
      } as never);
      expect(r.status).toBe(302); // over the cap still downloads
      expect(r.headers.get('location')).toBe('https://data.bharatlas.com/admin/states/LGD_States.parquet');
      await Promise.all(waits);
    }
    const row = db.raw.prepare("SELECT COALESCE(SUM(count), 0) AS n FROM download_counts WHERE layer_id = 'lgd_states'").get() as { n: number };
    return { counted: Number(row.n), db };
  };

  it('one address is counted at most DL_COUNT_PER_MINUTE times a minute on one isolate; it is still redirected', async () => {
    const { DL_COUNT_PER_MINUTE } = await import('../functions/lib/counters');
    expect((await loop(DL_COUNT_PER_MINUTE + 5, { freshIsolate: false })).counted).toBe(DL_COUNT_PER_MINUTE);
  });

  it('a loop spread over many isolates is capped too (the window is in D1, not the isolate)', async () => {
    const { DL_COUNT_PER_MINUTE } = await import('../functions/lib/counters');
    const { counted, db } = await loop(DL_COUNT_PER_MINUTE + 10, { freshIsolate: true });
    expect(counted).toBe(DL_COUNT_PER_MINUTE);
    // Another address has its own allowance.
    expect((await loop(3, { freshIsolate: true, ip: '198.51.100.7', db })).counted).toBe(DL_COUNT_PER_MINUTE + 3);
  });

  it('a D1 failure on the window check is logged and the download still redirects', async () => {
    const { onRequestGet } = await import('../functions/api/dl/[[path]]');
    (await import('../functions/lib/catalog-loader')).__resetCatalogForTest();
    const cat = { layers: [{ id: 'lgd_states', parquet: { url: 'https://pub-x.r2.dev/admin/states/LGD_States.parquet' } }] };
    const waits: Promise<unknown>[] = [];
    const db = { prepare: () => { throw new Error('D1 down'); } };
    const r = await onRequestGet({
      request: new Request('https://bharatlas.com/api/dl/admin/states/LGD_States.parquet', { headers: { 'user-agent': 'Firefox/130', 'cf-connecting-ip': '192.0.2.9' } }),
      params: { path: ['admin', 'states', 'LGD_States.parquet'] },
      env: { DB: db, ASSETS: { fetch: async () => new Response(JSON.stringify(cat)) } },
      waitUntil: (p: Promise<unknown>) => waits.push(p),
    } as never);
    expect(r.status).toBe(302);
    await expect(Promise.all(waits)).resolves.toBeDefined();
  });
});
