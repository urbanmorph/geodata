// Every collect write leaves a row in collect_attempts (Dec 2026 audit): the
// moderation, record-owner, notes, photo, link and sync writes used to write
// nothing, so a failure there left no trace. Each row says the event, the
// outcome (and the gate that refused it), the map and a reference; never an
// answer, a token, a name or an email.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, makeMap } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import * as ph from '../../functions/lib/photos';
import * as ai from '../../functions/lib/ai';
import type { Env } from '../../functions/types';

type TestEnv = Env & { DB: ReturnType<typeof sqliteD1> };
let env: TestEnv;
let pending: Promise<unknown>[];
const defer = (p: Promise<unknown>) => { pending.push(p); };
const settle = () => Promise.all(pending.splice(0));
const point = { type: 'Point', coordinates: [77.59, 12.97] };
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 4, 0, 0, 0xff, 0xd9]);
type M = Awaited<ReturnType<typeof makeMap>>;

const attempts = async (event: string) => {
  await settle();
  return env.DB.raw.prepare('SELECT * FROM collect_attempts WHERE event = ? ORDER BY id').all(event) as Record<string, unknown>[];
};
const addPoint = async (m: M) => {
  const r = await j(await h.addRecord(env, req('POST', `/collections/${m.id}/records`, m.edit,
    { geometry: point, properties: { name: 'Secret neem by my house' }, contributor: 'Asha Rao' }), m.id, defer));
  expect(r.status).toBe(200);
  return r.body as { id: string; edit_token: string };
};
/** No answer, contributor name or token in any logged column. */
const clean = (row: Record<string, unknown>, ...secrets: string[]) => {
  const text = JSON.stringify(row);
  for (const s of ['Secret neem', 'Asha Rao', ...secrets]) expect(text).not.toContain(s);
};

beforeEach(() => {
  pending = [];
  const objects = new Map<string, Uint8Array>();
  const r2 = {
    async put(key: string, body: Uint8Array) { objects.set(key, body); return { key }; },
    async head(key: string) { return objects.has(key) ? { key } : null; },
    async get(key: string) { const b = objects.get(key); return b ? { body: b, arrayBuffer: async () => b.slice().buffer } : null; },
    async delete(keys: string | string[]) { for (const k of [keys].flat()) objects.delete(k); },
  };
  env = { DB: sqliteD1(), R2: r2 as unknown as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' } as TestEnv;
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 }));
  vi.spyOn(console, 'log').mockImplementation(() => {});
  vi.spyOn(console, 'error').mockImplementation(() => {});
});

describe('moderation and record-owner writes are logged', () => {
  it('approve one point: ok, with the map and the point; a refusal names its gate and returns a reference', async () => {
    const m = await makeMap(env);
    const p = await addPoint(m);
    const ok = await j(await h.moderateRecord(env, req('POST', `/records/${p.id}/moderate`, m.admin, { status: 'published' }), p.id, defer));
    expect(ok.status).toBe(200);
    const no = await j(await h.moderateRecord(env, req('POST', `/records/${p.id}/moderate`, m.edit, { status: 'published' }), p.id, defer));
    expect(no.status).toBe(401);
    expect(no.body.attempt_id).toMatch(/^att_/);
    const rows = await attempts('moderate');
    expect(rows).toHaveLength(2);
    expect(rows[0]).toMatchObject({ outcome: 'ok', collection_id: m.id, gate: null });
    expect(String(rows[0].detail)).toContain(p.id);
    expect(rows[1]).toMatchObject({ outcome: 'rejected', gate: 'auth', attempt_id: no.body.attempt_id });
    for (const r of rows) clean(r, m.admin, m.edit, p.edit_token);
  });

  it('approve all: ok with the counts', async () => {
    const m = await makeMap(env);
    await addPoint(m);
    expect((await h.moderateAll(env, req('POST', `/collections/${m.id}/moderate-all`, m.admin, {}), m.id, defer)).status).toBe(200);
    const [row] = await attempts('moderate_all');
    expect(row).toMatchObject({ outcome: 'ok', collection_id: m.id });
    expect(String(row.detail)).toMatch(/changed 1/);
    clean(row, m.admin);
  });

  it('edit, de-identify and delete by the contributor', async () => {
    const m = await makeMap(env, { moderation: 0 });
    const p = await addPoint(m);
    expect((await h.editRecord(env, req('PATCH', `/records/${p.id}`, p.edit_token, { properties: { name: 'Another secret neem' } }), p.id, defer)).status).toBe(200);
    expect((await h.deidentifyRecordHandler(env, req('POST', `/records/${p.id}/deidentify`, p.edit_token), p.id, defer)).status).toBe(200);
    expect((await h.deleteRecordHandler(env, req('DELETE', `/records/${p.id}`, p.edit_token), p.id, defer)).status).toBe(200);
    const again = await h.deleteRecordHandler(env, req('DELETE', `/records/${p.id}`, p.edit_token), p.id, defer);
    expect(again.status).toBe(404);
    expect((await attempts('edit_record'))[0]).toMatchObject({ outcome: 'ok', collection_id: m.id });
    expect((await attempts('deidentify'))[0]).toMatchObject({ outcome: 'ok', collection_id: m.id });
    const del = await attempts('delete_record');
    expect(del.map((r) => [r.outcome, r.gate])).toEqual([['ok', null], ['rejected', 'not_found']]);
    for (const e of ['edit_record', 'deidentify', 'delete_record']) for (const r of await attempts(e)) clean(r, p.edit_token, 'Another secret');
  });

  it('a notes review with no notes yet is a refusal with its gate', async () => {
    const m = await makeMap(env);
    const p = await addPoint(m);
    const r = await ai.reviewAi(env, req('POST', `/records/${p.id}/ai`, m.admin, { action: 'discard' }), p.id, defer);
    expect(r.status).toBe(409);
    expect((await attempts('review_ai'))[0]).toMatchObject({ outcome: 'rejected', gate: 'conflict', collection_id: m.id });
  });
});

describe('photo, link and sync writes are logged', () => {
  it('a photo upload', async () => {
    const m = await makeMap(env, { fields: [{ key: 'pic', label: 'Photo', type: 'photo' }] });
    const r = await ph.uploadPhoto(env, req('POST', `/collections/${m.id}/photos`, m.edit, JPEG, { 'x-client-id': 'client-photo-0000000001' }), m.id, defer);
    expect(r.status).toBe(200);
    const [row] = await attempts('upload_photo');
    expect(row).toMatchObject({ outcome: 'ok', collection_id: m.id });
    clean(row, m.edit, 'client-photo-0000000001');
  });

  it('minting, turning off and replacing links never logs a token', async () => {
    const m = await makeMap(env);
    const minted = await j(await h.mintToken(env, req('POST', `/collections/${m.id}/tokens`, m.admin, { permission: 'edit', label: 'Ward 12 team' }), m.id, defer));
    expect(minted.status).toBe(200);
    expect((await h.revokeToken(env, req('DELETE', `/collections/${m.id}/tokens/${minted.body.id}`, m.admin), m.id, minted.body.id, defer)).status).toBe(200);
    const replaced = await j(await h.replaceAdminLink(env, req('POST', `/collections/${m.id}/admin-link`, m.admin), m.id, defer));
    expect(replaced.status).toBe(200);
    for (const e of ['mint_link', 'revoke_link', 'replace_admin_link']) {
      const [row] = await attempts(e);
      expect(row).toMatchObject({ outcome: 'ok', collection_id: m.id });
      clean(row, m.admin, minted.body.token, replaced.body.token, 'Ward 12 team');
    }
  });

  it('writing and deleting a synced keyring logs no key and only a short id', async () => {
    const id = 'a'.repeat(32), key = 'k'.repeat(43);
    const kreq = (method: string, body?: unknown) => new Request(`https://collect.test/api/collect/v1/keyrings/${id}`, {
      method, headers: { authorization: `Bearer ${key}`, 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined,
    });
    expect((await h.putKeyring(env, kreq('PUT', { blob: 'abc' }), id, defer)).status).toBe(200);
    expect((await h.deleteKeyring(env, kreq('DELETE'), id, defer)).status).toBe(200);
    for (const e of ['keyring_put', 'keyring_delete']) {
      const [row] = await attempts(e);
      expect(row).toMatchObject({ outcome: 'ok', collection_id: null });
      clean(row, key, id);
    }
  });
});

describe('an unexpected error', () => {
  it('is logged with its step and answered with a reference, not left to the router', async () => {
    const m = await makeMap(env);
    const p = await addPoint(m);
    vi.spyOn(env.DB, 'batch').mockRejectedValueOnce(new Error('D1_ERROR: storage reset'));
    const r = await j(await h.deleteRecordHandler(env, req('DELETE', `/records/${p.id}`, p.edit_token), p.id, defer));
    expect(r.status).toBe(500);
    expect(r.body.attempt_id).toMatch(/^att_/);
    const [row] = await attempts('delete_record');
    expect(row).toMatchObject({ outcome: 'rejected', gate: 'internal', attempt_id: r.body.attempt_id });
  });
});
