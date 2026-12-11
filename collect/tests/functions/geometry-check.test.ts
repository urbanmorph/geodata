// Audit 2026-12-12 B1: every path that stores a geometry (add, edit, import)
// refuses a shape that is not valid GeoJSON, and every JSON body has a size cap.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, makeMap } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import { MAX_JSON_BYTES, MAX_IMPORT_BYTES } from '../../functions/lib/http';
import type { Env } from '../../functions/types';

let env: Env;
const POINT = { type: 'Point', coordinates: [77.59, 12.97] };
const BAD = { type: 'Point', coordinates: [[77.59, 12.97], [77.6, 12.98]] };
const newMap = () => makeMap(env, { moderation: 0, geometry: ['point', 'line', 'polygon'] });
const add = async (m: { id: string; edit: string }, geometry: unknown, props: Record<string, unknown> = { name: 'Neem' }) =>
  j(await h.addRecord(env, req('POST', `/collections/${m.id}/records`, m.edit, { geometry, properties: props }), m.id));
const count = async (id: string) =>
  ((await env.DB.prepare('SELECT COUNT(*) AS n FROM records WHERE collection_id = ?').bind(id).first()) as { n: number }).n;

beforeEach(() => {
  env = { DB: sqliteD1(), R2: {} as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' };
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 }));
  vi.spyOn(console, 'log').mockImplementation(() => {});
});

describe('add a point', () => {
  it('refuses a malformed shape and stores nothing', async () => {
    const m = await newMap();
    for (const g of [BAD, { type: 'Polygon', coordinates: [] }, { type: 'LineString', coordinates: [[77.5, 12.9]] }]) {
      const r = await add(m, g);
      expect(r.status).toBe(400);
    }
    const r = await add(m, BAD);
    expect(r.body.error).toMatch(/Point.*one position/);
    expect(await count(m.id)).toBe(0);
  });

  it('still stores a valid point', async () => {
    const m = await newMap();
    expect((await add(m, POINT)).status).toBe(200);
  });

  it(`refuses a body over ${MAX_JSON_BYTES / 1e6} MB with 413 in plain words`, async () => {
    const m = await newMap();
    const r = await add(m, POINT, { name: 'x'.repeat(MAX_JSON_BYTES) });
    expect(r.status).toBe(413);
    expect(r.body.error).toMatch(/too large.*2 MB/);
  });

  it('refuses an over-size body even when it declares no length (streamed)', async () => {
    const m = await newMap();
    const big = new TextEncoder().encode(JSON.stringify({ geometry: POINT, properties: { name: 'x'.repeat(MAX_JSON_BYTES) } }));
    const stream = new ReadableStream({ start(c) { for (let i = 0; i < big.length; i += 65536) c.enqueue(big.slice(i, i + 65536)); c.close(); } });
    const request = new Request(`http://localhost:8789/api/collect/v1/collections/${m.id}/records`, {
      method: 'POST', headers: { authorization: `Bearer ${m.edit}`, 'content-type': 'application/json' }, body: stream, duplex: 'half',
    } as RequestInit);
    expect(request.headers.get('content-length')).toBeNull();
    expect((await h.addRecord(env, request, m.id)).status).toBe(413);
  });
});

describe('edit a point', () => {
  it('refuses moving it to a malformed shape and keeps the old one', async () => {
    const m = await newMap();
    const a = await add(m, POINT);
    const r = await j(await h.editRecord(env, req('PATCH', `/records/${a.body.id}`, a.body.edit_token, { geometry: BAD }), a.body.id));
    expect(r.status).toBe(400);
    expect(r.body.error).toMatch(/Point.*one position/);
    const row = (await env.DB.prepare('SELECT geometry FROM records WHERE id = ?').bind(a.body.id).first()) as { geometry: string };
    expect(JSON.parse(row.geometry)).toEqual(POINT);
  });
});

describe('import', () => {
  const importRows = async (m: { id: string; admin: string }, records: unknown[]) =>
    j(await h.importRecords(env, req('POST', `/collections/${m.id}/import`, m.admin, { records, source: 'Survey', rights_confirmed: true }), m.id));

  it('reports each malformed row by index and imports the good ones', async () => {
    const m = await newMap();
    const ring = [[77.5, 12.9], [77.6, 12.9], [77.6, 13.0], [77.5, 12.9]];
    const r = await importRows(m, [
      { geometry: POINT, properties: { name: 'ok' } },
      { geometry: BAD, properties: { name: 'bad point' } },
      { geometry: { type: 'Polygon', coordinates: [ring.slice(0, 3)] }, properties: { name: 'open ring' } },
      { geometry: { type: 'MultiPolygon', coordinates: [[ring], []] }, properties: { name: 'bad part' } },
      { geometry: { type: 'Polygon', coordinates: [ring] }, properties: { name: 'ok area' } },
    ]);
    expect(r.status).toBe(200);
    expect(r.body.imported).toBe(2);
    expect((r.body.errors as Array<{ index: number }>).map((e) => e.index)).toEqual([1, 2, 3]);
    expect(await count(m.id)).toBe(2);
  });

  it(`refuses a request over ${MAX_IMPORT_BYTES / 1e6} MB with 413`, async () => {
    const m = await newMap();
    const r = await importRows(m, [{ geometry: POINT, properties: { name: 'x'.repeat(MAX_IMPORT_BYTES) } }]);
    expect(r.status).toBe(413);
    expect(r.body.error).toMatch(/too large.*10 MB/);
  });
});
