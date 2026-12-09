// A layer's tables (catalog `tables`): files without geometry that ship beside a map (the Gujarat
// District Panchayat seats' village -> seat table). Listed with their downloads in the layer's
// detail and About panel, read through /schema and /query as <layer id>.<table id>, never a layer
// of their own (not in /layers, and nearby and locate answer 400).
import { readFileSync } from 'node:fs';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { __resetCatalogForTest } from '../functions/lib/catalog-loader';
import { clearMetadataCache, clearHeadCache } from '../functions/lib/parquet-r2';
import { clearValueIndexCache } from '../functions/lib/value-index';
import { tableLayer, toApiLayer, type CatalogData } from '../functions/lib/catalog-api';
import { classifyDownload } from '../functions/lib/r2-keys';
import { onRequestGet as layersIndex } from '../functions/api/v1/layers/index';
import { onRequestGet as layerDetail } from '../functions/api/v1/layers/[id]';
import { onRequestGet as schemaRoute } from '../functions/api/v1/layers/[id]/schema';
import { onRequestGet as queryRoute } from '../functions/api/v1/layers/[id]/query';
import { onRequestGet as layerLocateRoute } from '../functions/api/v1/layers/[id]/locate';
import { onRequestGet as nearbyRoute } from '../functions/api/v1/nearby';
import { onRequestGet as locateRoute } from '../functions/api/v1/locate';
import { handleMcp, API_ROUTES } from '../functions/lib/mcp';
import { aboutLayerHtml } from '../src/about-layer';
import { fakeR2 } from './helpers/fake-r2';

const TABLE = readFileSync(new URL('./fixtures/table-villages.parquet', import.meta.url));
const SEATS = readFileSync(new URL('./fixtures/sum-agg.parquet', import.meta.url));
const villages = {
  id: 'villages', title: 'Villages and their seats',
  description: 'Each village the orders list, with its LGD code, Taluka Panchayat seat and District Panchayat seat',
  rows: 4,
  csv: { url: 'https://data.bharatlas.com/e/seats/V.1.csv', bytes: 120 },
  parquet: { url: 'https://data.bharatlas.com/e/seats/V.2.parquet', bytes: TABLE.byteLength },
};
const CATALOG = {
  categories: { people: 'People' }, level_meta: {}, level_order: [],
  levels: { seats: { order: 1, plural: 'seats', category: 'people' } },
  layers: [{
    id: 'seats', level: 'seats', category: 'people', source: 'SEC', rows: 6, licence: 'CC-BY-4.0', provenance: 'curated',
    attribution: { primary: { name: 'State Election Commission', url: 'https://sec.example' } },
    parquet: { url: 'https://data.bharatlas.com/e/seats/S.parquet', bytes: SEATS.byteLength },
    tables: [villages],
  }],
} as unknown as CatalogData;
const R2 = fakeR2({ 'e/seats/V.2.parquet': TABLE, 'e/seats/S.parquet': SEATS });
const assets = {
  fetch: vi.fn(async (url: string) => (new URL(url).pathname === '/catalog.json'
    ? new Response(JSON.stringify(CATALOG))
    : new Response('<!doctype html>', { headers: { 'content-type': 'text/html' } }))),
};
const env = { ASSETS: assets, R2 };

type Handler = (ctx: never) => Promise<Response> | Response;
async function call(handler: Handler, path: string, params: Record<string, string> = {}) {
  const res = await handler({
    request: new Request(`https://bharatlas.com${path}`), env, params, waitUntil: () => {},
  } as never);
  return { status: res.status, body: JSON.parse(await res.text()) };
}

beforeEach(() => {
  __resetCatalogForTest(); clearMetadataCache(); clearHeadCache(); clearValueIndexCache();
});

describe('tableLayer', () => {
  it('resolves <layer>.<table> to the table, read as a layer with the layer\'s licence and credit', () => {
    const t = tableLayer(CATALOG, 'seats.villages');
    expect(t).toMatchObject({ id: 'seats.villages', rows: 4, parquet: villages.parquet, licence: 'CC-BY-4.0',
      attribution: CATALOG.layers[0].attribution });
    expect(t?.pmtiles).toBeUndefined();
  });
  it('is null for a layer id, an unknown table, an unknown layer and a malformed id', () => {
    for (const id of ['seats', 'seats.wards', 'nope.villages', 'seats..villages', 'seats.villages.x', '../seats.villages']) {
      expect(tableLayer(CATALOG, id), id).toBeNull();
    }
  });
});

describe('layer detail', () => {
  it('lists the tables with their query id, downloads and schema', () => {
    const api = toApiLayer(CATALOG.layers[0], CATALOG, true);
    expect(api.tables).toEqual([{
      id: 'seats.villages', title: villages.title, description: villages.description, rows: 4,
      downloads: { csv: villages.csv, parquet: villages.parquet },
      schema_url: '/api/v1/layers/seats.villages/schema',
      note: expect.stringMatching(/layer id.*\/schema.*\/query.*nearby and locate/s),
    }]);
  });
  it('the list leaves the tables out, and never lists a table as a layer', async () => {
    expect(toApiLayer(CATALOG.layers[0], CATALOG).tables).toBeUndefined();
    const { body } = await call(layersIndex, '/api/v1/layers');
    expect(body.data.map((l: { id: string }) => l.id)).toEqual(['seats']);
    expect(body.data[0].tables).toBeUndefined();
  });
  it('the detail route answers the tables', async () => {
    const { status, body } = await call(layerDetail, '/api/v1/layers/seats', { id: 'seats' });
    expect(status).toBe(200);
    expect(body.data.tables[0].id).toBe('seats.villages');
  });
});

describe('/schema and /query on a table id', () => {
  it('reads the table\'s columns from its parquet', async () => {
    const { status, body } = await call(schemaRoute, '/api/v1/layers/seats.villages/schema', { id: 'seats.villages' });
    expect(status).toBe(200);
    expect(body.data.row_count).toBe(4);
    expect(body.data.columns.map((c: { name: string }) => c.name))
      .toEqual(['district', 'taluka', 'dp_no', 'dp_name_latin', 'lgd_code', 'village', 'drawn']);
  });
  it('filters as a layer does: exact, case-insensitive', async () => {
    const { status, body } = await call(queryRoute, '/api/v1/layers/seats.villages/query?district=dang&dp_no=1', { id: 'seats.villages' });
    expect(status).toBe(200);
    expect(body.layer_id).toBe('seats.villages');
    expect(body.data.total).toBe(2);
    expect(body.data.rows.map((r: { village: string }) => r.village).sort()).toEqual(['Ahwa', 'Gadhvi']);
    const partial = await call(queryRoute, '/api/v1/layers/seats.villages/query?village=Ahw', { id: 'seats.villages' });
    expect(partial.body.data.total).toBe(0);
  });
  it('groups and counts', async () => {
    const { body } = await call(queryRoute, '/api/v1/layers/seats.villages/query?group_by=district', { id: 'seats.villages' });
    expect(body.data.counts).toEqual({ Dang: 3, Tapi: 1 });
  });
  it('an unknown table is a 404', async () => {
    const { status, body } = await call(queryRoute, '/api/v1/layers/seats.wards/query', { id: 'seats.wards' });
    expect(status).toBe(404);
    expect(body.error).toMatch(/seats\.wards/);
  });
});

describe('a table is not a map', () => {
  const NOT_A_MAP = /seats\.villages is a table without geometry, not a map layer/;
  it('nearby answers 400', async () => {
    const { status, body } = await call(nearbyRoute, '/api/v1/nearby?lat=21&lng=73&layer=seats.villages');
    expect(status).toBe(400);
    expect(body.error).toMatch(NOT_A_MAP);
    expect(body.error).toMatch(/\/api\/v1\/layers\/seats\.villages\/query/);
  });
  it('locate answers 400, on its own route and in layers=', async () => {
    const one = await call(layerLocateRoute, '/api/v1/layers/seats.villages/locate?lat=21&lng=73', { id: 'seats.villages' });
    expect(one.status).toBe(400);
    expect(one.body.error).toMatch(NOT_A_MAP);
    const many = await call(locateRoute, '/api/v1/locate?lat=21&lng=73&layers=seats,seats.villages');
    expect(many.status).toBe(400);
    expect(many.body.error).toMatch(NOT_A_MAP);
  });
  it('the detail route points to /schema and /query', async () => {
    const { status, body } = await call(layerDetail, '/api/v1/layers/seats.villages', { id: 'seats.villages' });
    expect(status).toBe(400);
    expect(body.error).toMatch(NOT_A_MAP);
  });
});

describe('the hosted MCP reads a table with the unchanged tools', () => {
  it('query_layer and get_layer_schema take the table id as layer_id', async () => {
    const rpc = async (name: string, args: Record<string, unknown>) => {
      const res = await handleMcp(new Request('https://bharatlas.com/mcp', {
        method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: args } }),
      }), env as never, { routes: API_ROUTES, rateLimit: async () => ({ ok: true as const }), waitUntil: () => {} });
      const j = await res.json() as { result: { content: { text: string }[]; isError?: boolean } };
      return { isError: j.result.isError, out: JSON.parse(j.result.content[0].text) };
    };
    const q = await rpc('query_layer', { layer_id: 'seats.villages', where: { lgd_code: '524100' } });
    expect(q.isError).toBeUndefined();
    expect(q.out.data.rows[0].village).toBe('Kanpura');
    const s = await rpc('get_layer_schema', { layer_id: 'seats.villages' });
    expect(s.out.data.row_count).toBe(4);
    const d = await rpc('get_layer_detail', { layer_id: 'seats' });
    expect(d.out.data.tables[0].id).toBe('seats.villages');
  });
});

describe('downloads', () => {
  it('the About panel lists each table\'s CSV and Parquet with sizes, under its own heading', () => {
    const html = aboutLayerHtml({ layer: CATALOG.layers[0] as never, meta: undefined, heading: { title: 'Seats', unit: 'seats' } });
    expect(html).toContain('<h3 class="about-panel__h">Table: Villages and their seats</h3>');
    const table = html.slice(html.indexOf('Table: Villages'));
    expect(table).toContain('href="/api/dl/e/seats/V.1.csv"');
    expect(table).toContain('href="/api/dl/e/seats/V.2.parquet"');
    expect(table).toMatch(/CSV<\/span><span class="map-popover__size">120 B/);
    expect(html.indexOf('Table: Villages')).toBeGreaterThan(html.indexOf('>Download</h3>'));
  });
  it('a layer without tables shows no table heading', () => {
    const { tables: _t, ...plain } = CATALOG.layers[0] as unknown as Record<string, unknown>;
    expect(aboutLayerHtml({ layer: plain as never, meta: undefined, heading: { title: 'Seats', unit: 'seats' } })).not.toContain('Table:');
  });
  it('a table file counts as a download of the table', () => {
    expect(classifyDownload('e/seats/V.1.csv', CATALOG)).toEqual({ layer_id: 'seats.villages', state_code: '', format: 'csv' });
    expect(classifyDownload('e/seats/V.2.parquet', CATALOG)).toEqual({ layer_id: 'seats.villages', state_code: '', format: 'parquet' });
  });
});
