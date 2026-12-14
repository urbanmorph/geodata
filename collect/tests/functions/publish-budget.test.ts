// Publishing a big map within a Worker's memory (Dec 2026 audit). The file is
// built from the points read a page at a time, only the columns it needs, and
// a running byte count stops it with a plain 413 before memory runs out. The
// file is the same, byte for byte, as when it was built in one go (so a
// republish with nothing new is still recognised as unchanged).
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, makeMap } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import type { Env } from '../../functions/types';

let env: Env & { DB: ReturnType<typeof sqliteD1> };
let files: Map<string, Uint8Array>;
let pending: Promise<unknown>[];
const defer = (p: Promise<unknown>) => { pending.push(p); };
const n = (table: string) => (env.DB.raw.prepare(`SELECT COUNT(*) AS n FROM ${table}`).get() as { n: number }).n;
type M = Awaited<ReturnType<typeof makeMap>>;

/** A synthetic map: `count` approved points, each with `size` characters of answer. */
function seed(m: M, count: number, size = 20) {
  const ins = env.DB.raw.prepare(`INSERT INTO records (id, collection_id, created_at, status, geometry, properties, contributor, edit_token_hash, ip_hash)
    VALUES (?, ?, ?, 'published', ?, ?, ?, 'x', 'ip')`);
  for (let i = 0; i < count; i++) {
    ins.run(`rec${String(i).padStart(6, '0')}`, m.id, new Date(Date.UTC(2026, 9, 1, 0, 0, i % 5)).toISOString(),
      JSON.stringify({ type: 'Point', coordinates: [77.59 + i / 1e4, 12.97] }), JSON.stringify({ name: `T${i} ${'x'.repeat(size)}` }), i % 3 ? `C${i % 7}` : null);
  }
}
const publish = async (m: M, limits?: { maxBytes?: number; pageSize?: number }) => {
  const r = await j(await h.publish(env, req('POST', `/collections/${m.id}/publish`, m.admin, {}), m.id, defer, limits));
  await Promise.all(pending.splice(0));
  return r;
};
const geojson = () => JSON.parse(new TextDecoder().decode([...files].find(([k]) => k.endsWith('.geojson'))![1]));

beforeEach(() => {
  files = new Map();
  pending = [];
  const r2 = {
    async put(key: string, body: ArrayBuffer | string) {
      const bytes = typeof body === 'string' ? new TextEncoder().encode(body) : new Uint8Array(body);
      files.set(key, bytes);
      return { key, size: bytes.byteLength };
    },
    async delete(keys: string | string[]) { for (const k of [keys].flat()) files.delete(k); },
  };
  env = { DB: sqliteD1(), R2: r2 as unknown as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' } as typeof env;
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 }));
  vi.spyOn(console, 'log').mockImplementation(() => {});
  vi.spyOn(console, 'error').mockImplementation(() => {});
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('publishing a big map', () => {
  it('reads the points a page at a time, newest first, and publishes every one', async () => {
    const m = await makeMap(env, { moderation: 0 });
    seed(m, 23);
    const pages: string[] = [];
    const real = env.DB.prepare.bind(env.DB);
    env.DB.prepare = ((sql: string) => { if (/FROM records/.test(sql) && /LIMIT/.test(sql)) pages.push(sql); return real(sql); }) as typeof env.DB.prepare;
    const r = await publish(m, { pageSize: 5 });
    expect(r.status).toBe(200);
    expect(r.body.feature_count).toBe(23);
    expect(pages.length).toBe(5); // 5 + 5 + 5 + 5 + 3
    for (const sql of pages) expect(sql).not.toMatch(/SELECT \*/); // only the columns the file needs
    const names = geojson().features.map((f: { properties: { name: string } }) => f.properties.name.split(' ')[0]);
    expect(new Set(names).size).toBe(23);
    // Newest first, ties by id, as before.
    const order = env.DB.raw.prepare(`SELECT properties FROM records WHERE collection_id = ? ORDER BY created_at DESC, id DESC`).all(m.id) as { properties: string }[];
    expect(names).toEqual(order.map((o) => JSON.parse(o.properties).name.split(' ')[0]));
  });

  it('pages or not, the file is the same, so a republish with nothing new is unchanged', async () => {
    const m = await makeMap(env, { moderation: 0 });
    seed(m, 12);
    const first = await publish(m, { pageSize: 1000 });
    const again = await publish(m, { pageSize: 4 });
    expect(again.body).toMatchObject({ unchanged: true, version: first.body.version });
  });

  it('stops with a plain 413 when the file would be too big, and keeps nothing', async () => {
    const m = await makeMap(env, { moderation: 0 });
    seed(m, 40, 500); // about 22 KB of GeoJSON
    const r = await publish(m, { maxBytes: 10_000, pageSize: 7 });
    expect(r.status).toBe(413);
    expect(r.body.error).toMatch(/^This map is too large to publish in one go/);
    expect(r.body.error).not.toMatch(/—/); // no em-dash in what the owner reads
    expect(r.body.attempt_id).toMatch(/^att_/);
    expect([files.size, n('submissions'), n('publications')]).toEqual([0, 0, 0]);
    const log = env.DB.raw.prepare(`SELECT outcome, gate FROM collect_attempts WHERE event = 'publish'`).get();
    expect(log).toEqual({ outcome: 'rejected', gate: 'too_large' });
  });

  it('credits contributors and counts geometry types across all pages', async () => {
    const m = await makeMap(env, { moderation: 0 });
    seed(m, 14);
    const r = await publish(m, { pageSize: 3 });
    expect(r.status).toBe(200);
    expect(r.body.attribution).toContain('7 contributors'); // C0 to C6, spread over five pages
    const sub = env.DB.raw.prepare('SELECT geometry_types, feature_count, bytes FROM submissions').get() as Record<string, unknown>;
    expect(sub).toMatchObject({ geometry_types: 'Point', feature_count: 14 });
    expect(sub.bytes).toBe([...files].find(([k]) => k.endsWith('.geojson'))![1].byteLength);
  });
});
