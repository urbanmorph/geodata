// Publishing a map to the catalog stores everything (GeoJSON + contributors
// file in R2; submission, admin token, collection link and publication rows in
// D1) or nothing, and every outcome is logged with a reference. The old code
// wrote six things one after another with no rollback and no failure log.
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, makeMap } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import type { Env } from '../../functions/types';

let env: Env & { DB: ReturnType<typeof sqliteD1> };
let objects: Map<string, number>;
let failPut = false;
let pending: Promise<unknown>[];
const defer = (p: Promise<unknown>) => { pending.push(p); };

const n = async (table: string) => ((await env.DB.prepare(`SELECT COUNT(*) AS n FROM ${table}`).first()) as { n: number }).n;

async function mapWithAPoint(): Promise<{ id: string; admin: string }> {
  const m = await makeMap(env, { moderation: 0 });
  const add = await h.addRecord(env, req('POST', `/collections/${m.id}/records`, m.edit,
    { geometry: { type: 'Point', coordinates: [77.59, 12.97] }, properties: { name: 'Neem' } }), m.id);
  expect(add.status).toBe(200);
  return m;
}
async function publish(m: { id: string; admin: string }) {
  const r = await j(await h.publish(env, req('POST', `/collections/${m.id}/publish`, m.admin, {}), m.id, defer));
  await Promise.all(pending);
  return r;
}
const publishAttempts = async () =>
  ((await env.DB.prepare(`SELECT * FROM collect_attempts WHERE event = 'publish'`).all()).results as Record<string, unknown>[]);

beforeEach(() => {
  objects = new Map();
  failPut = false;
  pending = [];
  const r2 = {
    async put(key: string, body: ArrayBuffer | string) {
      if (failPut) throw new Error('R2 put failed: network connection lost');
      const size = typeof body === 'string' ? new TextEncoder().encode(body).byteLength : body.byteLength;
      objects.set(key, size);
      return { key, size };
    },
    async delete(keys: string | string[]) { for (const k of [keys].flat()) objects.delete(k); },
  };
  env = { DB: sqliteD1(), R2: r2 as unknown as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' } as typeof env;
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 })); // no network in tests
  vi.spyOn(console, 'log').mockImplementation(() => {});
  vi.spyOn(console, 'error').mockImplementation(() => {});
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('publish', () => {
  it('stores both files and all four rows, and logs the attempt with its reference', async () => {
    const m = await mapWithAPoint();
    const r = await publish(m);
    expect(r.status).toBe(200);
    expect(r.body.attempt_id).toMatch(/^att_/);
    expect(objects.size).toBe(2);
    expect(await n('submissions')).toBe(1);
    expect(await n('submission_tokens')).toBe(1);
    expect(await n('publications')).toBe(1);
    const sub = await env.DB.prepare('SELECT collection_id, collection_version FROM submissions').first();
    expect(sub).toEqual({ collection_id: m.id, collection_version: 1 });
    expect((await publishAttempts())[0]).toMatchObject({ outcome: 'ok', attempt_id: r.body.attempt_id, submission_id: r.body.submission_id });
  });

  it('keeps both files in one random folder, which the reply does not name', async () => {
    const r = await publish(await mapWithAPoint());
    const sid = r.body.submission_id as string;
    const { r2_key } = (await env.DB.prepare('SELECT r2_key FROM submissions').first()) as { r2_key: string };
    const folder = r2_key.split('/')[2];
    expect(folder).toMatch(/^[\w-]{22}$/);
    expect([...objects.keys()].sort()).toEqual([`community/${sid}/${folder}/${sid}.geojson`, `community/${sid}/${folder}/contributors.json`].sort());
    expect(((await env.DB.prepare('SELECT r2_key FROM publications').first()) as { r2_key: string }).r2_key).toBe(r2_key);
    expect(JSON.stringify(r.body)).not.toContain(folder);
  });

  it('tells the owner in plain words that a person reviews it first (no em-dash, says bharatlas)', async () => {
    const r = await publish(await mapWithAPoint());
    expect(r.body.message).toMatch(/bharatlas/);
    expect(r.body.message).not.toMatch(/—|catalog/i);
  });

  it('a republish with nothing new sends nothing again, naming the version; a changed map publishes v2', async () => {
    const m = await mapWithAPoint();
    expect((await publish(m)).status).toBe(200);
    const again = await publish(m);
    expect(again.status).toBe(200);
    expect(again.body).toMatchObject({ version: 1, unchanged: true });
    expect(await n('publications')).toBe(1);
    expect(objects.size).toBe(2);
    expect((await publishAttempts()).map((a) => a.detail)).toContain('unchanged since v1: same submission, new admin token');
    env.DB.raw.exec(`DELETE FROM submissions`); // the submission was removed: nothing to return
    expect((await publish(m)).body.error).toBe('nothing new since v1');
    env.DB.raw.exec(`UPDATE records SET properties = '{"name":"Peepal"}'`);
    expect((await publish(m)).status).toBe(200);
    expect(await n('publications')).toBe(2);
  });

  it('keeps nothing when a file cannot be stored, and logs why', async () => {
    const m = await mapWithAPoint();
    failPut = true;
    const r = await publish(m);
    expect(r.status).toBe(500);
    expect(String(r.body.error)).toMatch(/nothing was kept/i);
    expect(await n('submissions')).toBe(0);
    expect(await n('publications')).toBe(0);
    expect((await publishAttempts())[0]).toMatchObject({ outcome: 'rejected', gate: 'persist', step: 'store_file', attempt_id: r.body.attempt_id });
  });

  it('keeps nothing when a row cannot be written (files deleted), and logs why', async () => {
    const m = await mapWithAPoint();
    // Only the save step touches submission_tokens (publish reads publications earlier).
    env.DB.raw.exec('DROP TABLE submission_tokens');
    const r = await publish(m);
    expect(r.status).toBe(500);
    expect(objects.size).toBe(0);
    expect(await n('submissions')).toBe(0);
    const [a] = await publishAttempts();
    expect(a).toMatchObject({ gate: 'persist', step: 'write_rows', cleanup: 'deleted 2 file(s)' });
    expect(String(a.detail)).toMatch(/submission_tokens/);
    expect(await n('publications')).toBe(0);
  });

  it('logs every refused publish with a reference', async () => {
    const m = await mapWithAPoint();
    const wrong = await j(await h.publish(env, req('POST', `/collections/${m.id}/publish`, 'adm_wrongtoken', {}), m.id, defer));
    await Promise.all(pending);
    expect(wrong.status).toBe(401);
    expect(wrong.body.attempt_id).toMatch(/^att_/);
    const missing = await j(await h.publish(env, req('POST', '/collections/nope/publish', m.admin, {}), 'nope', defer));
    await Promise.all(pending);
    expect(missing.status).toBe(401);
    expect((await publishAttempts()).map((a) => [a.gate, a.attempt_id])).toEqual([
      ['auth', wrong.body.attempt_id], ['auth', missing.body.attempt_id],
    ]);
  });

  it('turns an unexpected crash into a logged, referenced 500 with the stack', async () => {
    const m = await mapWithAPoint();
    env.DB.raw.exec(`UPDATE collections SET schema_doc = '{not json'`);
    const r = await publish(m);
    expect(r.status).toBe(500);
    expect(r.body.attempt_id).toMatch(/^att_/);
    const [a] = await publishAttempts();
    expect(a).toMatchObject({ outcome: 'rejected', gate: 'internal', step: 'internal', attempt_id: r.body.attempt_id });
    expect(String(a.detail)).toMatch(/JSON[\s\S]*at /);
  });

  it('logs the submission id with a failed save', async () => {
    const m = await mapWithAPoint();
    failPut = true;
    await publish(m);
    expect((await publishAttempts())[0].submission_id).toEqual(expect.any(String));
  });
});
