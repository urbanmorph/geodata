// Bulk import (Create map & import, Manage import, the MCP's import_points):
// every row is accounted for. The response says how many were added and why
// each refused row was refused; the attempt log records the counts, the
// grouped reasons, and any rows the browser skipped before sending. Rows are
// written in batches, so a 5000-row import never runs out of database calls
// part way, and a failed write is reported with how many were saved.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, makeMap } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import type { Env } from '../../functions/types';

let env: Env & { DB: ReturnType<typeof sqliteD1> };
let pending: Promise<unknown>[];
const defer = (p: Promise<unknown>) => { pending.push(p); };


const newMap = () => makeMap(env, { name: 'Footpaths', purpose: 'Rate footpaths', fields: [
  { key: 'segment', label: 'Segment', type: 'text', required: true },
  { key: 'surface', label: 'Surface', type: 'select', options: ['Good', 'Bad'] },
] });
const rec = (segment: string, surface?: string) =>
  ({ geometry: { type: 'Point', coordinates: [77.59, 12.99] }, properties: { segment, ...(surface ? { surface } : {}) } });
async function importRows(m: { id: string; admin: string }, records: unknown[], extra: Record<string, unknown> = {}) {
  const r = await j(await h.importRecords(env, req('POST', `/collections/${m.id}/import`, m.admin, {
    records, source: 'Pedaluru x MCU', rights_confirmed: true, ...extra,
  }), m.id, defer));
  await Promise.all(pending);
  return r;
}
const count = async (id: string) =>
  ((await env.DB.prepare('SELECT COUNT(*) AS n FROM records WHERE collection_id = ?').bind(id).first()) as { n: number }).n;
const importLogs = async () =>
  (await env.DB.prepare(`SELECT * FROM collect_attempts WHERE event = 'import'`).all()).results as Record<string, unknown>[];

beforeEach(() => {
  env = { DB: sqliteD1(), R2: {} as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' } as typeof env;
  pending = [];
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 }));
  vi.spyOn(console, 'log').mockImplementation(() => {});
  vi.spyOn(console, 'error').mockImplementation(() => {});
});

describe('import report', () => {
  it('says how many were added and why each refused row was refused, with a reference', async () => {
    const m = await newMap();
    const r = await importRows(m, [rec('A', 'Good'), rec('B', 'Missing'), rec('C'), rec('', 'Bad'), rec('D', 'Missing')]);
    expect(r.status).toBe(200);
    expect(r.body).toMatchObject({ imported: 2, total: 5, attempt_id: expect.stringMatching(/^att_/) });
    expect(r.body.errors.map((e: { index: number }) => e.index)).toEqual([1, 3, 4]);
    expect(await count(m.id)).toBe(2);
  });

  it('logs the counts, the grouped reasons and the rows the browser skipped before sending', async () => {
    const m = await newMap();
    await importRows(m, [rec('A', 'Good'), rec('B', 'Missing'), rec('D', 'Missing')], {
      client_skipped: { count: 4, reasons: [{ reason: 'no geometry (needs a geometry or lng/lat columns)', count: 4 }] },
    });
    const [log] = await importLogs();
    expect(log).toMatchObject({ outcome: 'ok', attempt_id: expect.stringMatching(/^att_/) });
    expect(String(log.detail)).toContain('1 of 7 rows in the file added'); // 3 sent + 4 skipped
    expect(String(log.detail)).toContain('Surface: "Missing" is not an allowed option (2)');
    expect(String(log.detail)).toContain('skipped in the browser: 4');
    expect(String(log.detail)).toContain('no geometry (needs a geometry or lng/lat columns) (4)');
  });

  it('turns an unexpected crash into a logged, referenced 500 that says nothing was imported', async () => {
    const m = await newMap();
    env.DB.raw.exec(`UPDATE collections SET schema_doc = '{not json'`);
    const r = await importRows(m, [rec('A', 'Good')]);
    expect(r.status).toBe(500);
    expect(r.body).toEqual({ error: 'Something went wrong on our side and nothing was imported. Please try again.', attempt_id: expect.stringMatching(/^att_/) });
    const [log] = await importLogs();
    expect(log).toMatchObject({ outcome: 'rejected', gate: 'internal', step: 'internal', attempt_id: r.body.attempt_id, collection_id: m.id });
    expect(typeof log.ip_hash).toBe('string');
    expect(typeof log.duration_ms).toBe('number');
    expect(String(log.detail)).toMatch(/JSON[\s\S]*at /);
  });

  it('writes 1200 rows in batches, not one database call per row', async () => {
    const m = await newMap();
    const batch = vi.spyOn(env.DB, 'batch');
    const r = await importRows(m, Array.from({ length: 1200 }, (_, i) => rec(`S${i}`, 'Good')));
    expect(r.body.imported).toBe(1200);
    expect(await count(m.id)).toBe(1200);
    expect(batch.mock.calls.length).toBeGreaterThan(0);
    expect(batch.mock.calls.length).toBeLessThanOrEqual(12);
  });

  it('a failed write says how many were saved, and is logged with the error', async () => {
    const m = await newMap();
    const real = env.DB.batch.bind(env.DB);
    let calls = 0;
    vi.spyOn(env.DB, 'batch').mockImplementation(async (stmts) => {
      if (++calls === 2) throw new Error('D1_ERROR: database overloaded');
      return real(stmts);
    });
    const r = await importRows(m, Array.from({ length: 600 }, (_, i) => rec(`S${i}`, 'Good'))); // batches of 250
    expect(r.status).toBe(500);
    expect(r.body).toMatchObject({ imported: 250, total: 600, attempt_id: expect.stringMatching(/^att_/) });
    expect(String(r.body.error)).toMatch(/250 of 600.*were added.*try again/i);
    expect(await count(m.id)).toBe(250);
    const [log] = await importLogs();
    expect(log).toMatchObject({ outcome: 'rejected', gate: 'persist', step: 'write_rows' });
    expect(String(log.detail)).toMatch(/database overloaded/);
  });

  it('a refused import (bad link, no source) is logged too', async () => {
    const m = await newMap();
    const r = await j(await h.importRecords(env, req('POST', `/collections/${m.id}/import`, 'adm_wrong', { records: [rec('A')], source: 'x', rights_confirmed: true }), m.id, defer));
    await Promise.all(pending);
    expect(r.status).toBe(401);
    expect(r.body.attempt_id).toMatch(/^att_/);
    expect((await importLogs())[0]).toMatchObject({ outcome: 'rejected', gate: 'auth' });
  });
});
