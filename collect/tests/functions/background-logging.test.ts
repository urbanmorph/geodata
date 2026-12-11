// Work done after the answer (locate enrichment, the model's notes, clearing
// abandoned photos, caching the stats) never fails the request, and never fails
// silently either: a failure goes to the Worker log.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, makeMap } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import * as ph from '../../functions/lib/photos';
import type { Env } from '../../functions/types';

type TestEnv = Env & { DB: ReturnType<typeof sqliteD1> };
let env: TestEnv;
let pending: Promise<unknown>[];
let errors: string[];
const defer = (p: Promise<unknown>) => { pending.push(p); };
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 4, 0, 0, 0xff, 0xd9]);

beforeEach(() => {
  pending = [];
  errors = [];
  env = { DB: sqliteD1(), R2: {} as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' } as TestEnv;
  vi.spyOn(console, 'log').mockImplementation(() => {});
  vi.spyOn(console, 'error').mockImplementation((...a: unknown[]) => { errors.push(a.map(String).join(' ')); });
});

describe('background work is logged when it fails', () => {
  it('enrichment of a new point: the point is saved, the failure logged', async () => {
    const m = await makeMap(env, { moderation: 0 });
    // locate answers, but writing its context fails.
    vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ results: { admin: [{ level: 'state', feature: { properties: { STNAME: 'Karnataka' } } }] } })));
    const update = env.DB.prepare.bind(env.DB);
    env.DB.prepare = ((sql: string) => {
      if (/^UPDATE records SET .*admin_ctx/.test(sql)) throw new Error('D1 down');
      return update(sql);
    }) as typeof env.DB.prepare;
    const r = await j(await h.addRecord(env, req('POST', `/collections/${m.id}/records`, m.edit,
      { geometry: { type: 'Point', coordinates: [77.59, 12.97] }, properties: { name: 'Neem' } }), m.id, defer));
    await Promise.all(pending);
    expect(r.status).toBe(200);
    expect(errors.join('\n')).toMatch(/collect bg enrich.*failed/);
  });

  it('clearing abandoned photos: the upload succeeds, the failure logged', async () => {
    vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 }));
    const objects = new Map<string, Uint8Array>();
    env.R2 = {
      async put(key: string, body: ArrayBuffer) { objects.set(key, new Uint8Array(body)); return { key }; },
      async delete() { throw new Error('R2 down'); },
    } as unknown as R2Bucket;
    const m = await makeMap(env);
    const upload = (n: number) => ph.uploadPhoto(env, req('POST', `/collections/${m.id}/photos`, m.edit, JPEG,
      { 'x-client-id': `client-photo-bg-${n}-xxxxxxxx`, 'x-photo-meta': JSON.stringify({ lat: 12.97, lng: 77.59, source: 'camera' }) }), m.id, defer);
    const old = await j(await upload(1));
    env.DB.raw.prepare('UPDATE collect_photos SET created_at = ? WHERE id = ?').run('2020-01-01T00:00:00.000Z', old.body.id);
    const r = await upload(2);
    await Promise.all(pending);
    expect(r.status).toBe(200);
    expect(errors.join('\n')).toMatch(/collect bg purgeOrphans.*failed/);
  });

  it('caching the stats: the counts are answered, the failure logged', async () => {
    vi.stubGlobal('caches', { default: { match: async () => undefined, put: async () => { throw new Error('cache down'); } } });
    const r = await h.getStats(env, req('GET', '/stats'), defer);
    await Promise.all(pending);
    expect(r.status).toBe(200);
    expect(errors.join('\n')).toMatch(/collect bg stats cache.*failed/);
    vi.unstubAllGlobals();
  });
});
