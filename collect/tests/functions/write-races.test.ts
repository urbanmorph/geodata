// Write races (Dec 2026 audit): what happens when two writes cross, or a reply
// is lost and the request is sent again.
//   - approve refuses a point edited since the owner opened it (records.rev)
//   - map settings and form saves are compare-and-set (settings_rev)
//   - a repeated create (same client key) returns the same map with new links
//   - a repeated publish returns the same submission with a new admin token
//   - a point's D1 rows change before its photo files are deleted
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, createMap, makeMap } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import * as ph from '../../functions/lib/photos';
import * as ai from '../../functions/lib/ai';
import type { Env } from '../../functions/types';

type TestEnv = Env & { DB: ReturnType<typeof sqliteD1> };
let env: TestEnv;
let objects: Map<string, Uint8Array>;
let pending: Promise<unknown>[];
let failDelete = false;
const defer = (p: Promise<unknown>) => { pending.push(p); };
const settle = () => Promise.all(pending.splice(0));

const point = { type: 'Point', coordinates: [77.59, 12.97] };
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 4, 0, 0, 0xff, 0xd9]);
const rowOf = (id: string) => env.DB.raw.prepare('SELECT * FROM records WHERE id = ?').get(id) as Record<string, any>;
const count = (sql: string, ...a: unknown[]) => (env.DB.raw.prepare(sql).get(...(a as never[])) as { n: number }).n;

type M = { id: string; admin: string; edit: string; view: string };
const add = async (m: M, props: Record<string, unknown> = { name: 'Neem' }, token = m.edit) =>
  j(await h.addRecord(env, req('POST', `/collections/${m.id}/records`, token, { geometry: point, properties: props }), m.id, defer));
const edit = async (id: string, token: string, body: Record<string, unknown>) =>
  j(await h.editRecord(env, req('PATCH', `/records/${id}`, token, body), id, defer));
const moderate = async (m: M, id: string, body: Record<string, unknown>) =>
  j(await h.moderateRecord(env, req('POST', `/records/${id}/moderate`, m.admin, body), id));
const moderateAll = async (m: M, body: Record<string, unknown>) =>
  j(await h.moderateAll(env, req('POST', `/collections/${m.id}/moderate-all`, m.admin, body), m.id));
const listed = async (m: M) => (await j(await h.listRecords(env, req('GET', `/collections/${m.id}/records`, m.admin), m.id))).body.features as any[];

beforeEach(() => {
  objects = new Map();
  pending = [];
  failDelete = false;
  const r2 = {
    async put(key: string, body: ArrayBuffer | Uint8Array | string) {
      const bytes = typeof body === 'string' ? new TextEncoder().encode(body) : new Uint8Array(body as ArrayBuffer);
      objects.set(key, bytes);
      return { key, size: bytes.byteLength };
    },
    async get(key: string) { const b = objects.get(key); return b ? { body: b, arrayBuffer: async () => b.slice().buffer } : null; },
    async delete(keys: string | string[]) {
      if (failDelete) throw new Error('R2 delete failed');
      for (const k of [keys].flat()) objects.delete(k);
    },
  };
  env = { DB: sqliteD1(), R2: r2 as unknown as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' } as TestEnv;
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 }));
  vi.spyOn(console, 'log').mockImplementation(() => {});
  vi.spyOn(console, 'error').mockImplementation(() => {});
});

// ---- 1. moderation race ----------------------------------------------------------

describe('a point changed since the owner opened it is not approved', () => {
  it('records start at rev 0; the list and the record editor say so', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const a = await add(m);
    expect(a.body.rev).toBe(0);
    expect((await listed(m))[0].properties._rev).toBe(0);
    const got = await j(await h.getRecordForEdit(env, req('GET', `/records/${a.body.id}`, m.admin), a.body.id));
    expect(got.body.rev).toBe(0);
  });

  it('an edit of the answers or the shape bumps rev; an edit that sends neither does not', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const a = await add(m);
    const e1 = await edit(a.body.id, a.body.edit_token, { properties: { name: 'Peepal' } });
    expect(e1.body.rev).toBe(1);
    await edit(a.body.id, a.body.edit_token, { geometry: { type: 'Point', coordinates: [77.6, 12.98] } });
    expect(rowOf(a.body.id).rev).toBe(2);
    await edit(a.body.id, a.body.edit_token, {});
    expect(rowOf(a.body.id).rev).toBe(2);
  });

  it('approve with the rev shown publishes; with an older rev answers 409 with the new version, and stays pending', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const a = await add(m);
    const shown = (await listed(m))[0].properties._rev;
    await edit(a.body.id, a.body.edit_token, { properties: { name: 'Something else' } }); // the contributor, meanwhile
    const r = await moderate(m, a.body.id, { status: 'published', rev: shown });
    expect(r.status).toBe(409);
    expect(r.body.error).toBe('This point changed since you opened it. Reload to see the new version.');
    expect(r.body.record.properties).toMatchObject({ name: 'Something else', _rev: 1, _status: 'pending' });
    expect(rowOf(a.body.id).status).toBe('pending');
    const again = await moderate(m, a.body.id, { status: 'published', rev: r.body.record.properties._rev });
    expect(again.status).toBe(200);
    expect(again.body).toMatchObject({ status: 'published', rev: 1 });
  });

  it('approve without a rev still works (bharatlas MCP callers)', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const a = await add(m);
    await edit(a.body.id, a.body.edit_token, { properties: { name: 'Peepal' } });
    expect((await moderate(m, a.body.id, { status: 'published' })).status).toBe(200);
  });

  it('a rev that is not a whole number is refused; a deleted point is 404', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const a = await add(m);
    for (const rev of ['0', -1, 1.5, null]) expect((await moderate(m, a.body.id, { status: 'published', rev })).status).toBe(400);
    env.DB.raw.exec(`DELETE FROM records`);
    expect((await moderate(m, a.body.id, { status: 'published', rev: 0 })).status).toBe(404);
  });

  it('place lookup and photo notes do not bump rev (no false conflicts)', async () => {
    vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ results: [{ layer: 'lgd_states', properties: { state_name: 'Karnataka' } }] }), { status: 200 }));
    const m = await makeMap(env, { moderation: 1 });
    const a = await add(m);
    await settle();
    expect(rowOf(a.body.id).rev).toBe(0);
  });

  it('a bulk import that changes a row bumps its rev; one that changes nothing does not', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const imp = (name: string) => h.importRecords(env, req('POST', `/collections/${m.id}/import`, m.admin, {
      records: [{ geometry: point, properties: { name }, client_id: 'row-1' }], source: 'Survey', rights_confirmed: true,
    }), m.id, defer);
    await imp('Neem');
    const id = (env.DB.raw.prepare('SELECT id FROM records').get() as { id: string }).id;
    await imp('Neem');
    expect(rowOf(id).rev).toBe(0);
    await imp('Peepal');
    expect(rowOf(id).rev).toBe(1);
  });

  it('accepting photo notes over a stale point answers 409 and keeps the contributor edit', async () => {
    const m = await makeMap(env, {
      moderation: 0, mode: 'photos_ai',
      fields: [{ key: 'pic', label: 'Photo', type: 'photo', required: true }, { key: 'kind', label: 'Kind', type: 'text', required: true }],
    });
    const up = await j(await ph.uploadPhoto(env, req('POST', `/collections/${m.id}/photos`, m.edit, JPEG, { 'x-client-id': 'client-photo-1-xxxxxxxx' }), m.id));
    const a = await add(m, { pic: [up.body.id] });
    env.DB.raw.prepare(`UPDATE records SET ai = ? WHERE id = ?`).run(JSON.stringify({ status: 'done', answers: { kind: 'Plastic' } }), a.body.id);
    await edit(a.body.id, a.body.edit_token, { properties: { pic: [up.body.id], kind: 'Debris' } });
    const r = await j(await ai.reviewAi(env, req('POST', `/records/${a.body.id}/ai`, m.admin, { action: 'accept', approve: true, rev: 0 }), a.body.id));
    expect(r.status).toBe(409);
    expect(rowOf(a.body.id).status).toBe('pending');
    const ok = await j(await ai.reviewAi(env, req('POST', `/records/${a.body.id}/ai`, m.admin, { action: 'accept', approve: true, rev: 1 }), a.body.id));
    expect(ok.status).toBe(200);
    expect(ok.body.rev).toBe(2);
    expect(JSON.parse(rowOf(a.body.id).properties).kind).toBe('Debris');
  });
});

describe('approve all moves only the points the owner saw, as they saw them', () => {
  it('with a seen list: moves matching revs, skips changed ones (counted) and new ones', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const a = await add(m, { name: 'A' });
    const b = await add(m, { name: 'B' });
    const seen = (await listed(m)).map((f) => ({ id: f.id, rev: f.properties._rev }));
    await edit(b.body.id, b.body.edit_token, { properties: { name: 'B changed' } });
    const c = await add(m, { name: 'C, added after' });
    const r = await moderateAll(m, { to: 'published', seen });
    expect(r.status).toBe(200);
    expect(r.body).toMatchObject({ changed: 1, stale: 1, skipped: 0 });
    expect([rowOf(a.body.id).status, rowOf(b.body.id).status, rowOf(c.body.id).status]).toEqual(['published', 'pending', 'pending']);
  });

  it('rejecting with a seen list works the same way', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const a = await add(m);
    const b = await add(m);
    await edit(b.body.id, b.body.edit_token, { properties: { name: 'x' } });
    const r = await moderateAll(m, { to: 'rejected', seen: [{ id: a.body.id, rev: 0 }, { id: b.body.id, rev: 0 }] });
    expect(r.body).toMatchObject({ changed: 1, stale: 1 });
    expect(rowOf(b.body.id).status).toBe('pending');
  });

  it('ignores points of another map in the list', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const other = await makeMap(env, { moderation: 1 });
    const o = await add(other);
    const r = await moderateAll(m, { to: 'published', seen: [{ id: o.body.id, rev: 0 }] });
    expect(r.body.changed).toBe(0);
    expect(rowOf(o.body.id).status).toBe('pending');
  });

  it('refuses a list over 500 entries or with a bad entry', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const many = Array.from({ length: 501 }, (_, i) => ({ id: `id${i}`, rev: 0 }));
    expect((await moderateAll(m, { seen: many })).status).toBe(400);
    for (const bad of [[{ id: 'a' }], [{ id: 1, rev: 0 }], [{ id: 'a b', rev: 0 }], 'x', [null]]) {
      expect((await moderateAll(m, { seen: bad })).status).toBe(400);
    }
  });

  it('without a list keeps the old behaviour (bharatlas MCP callers)', async () => {
    const m = await makeMap(env, { moderation: 1 });
    const a = await add(m);
    await edit(a.body.id, a.body.edit_token, { properties: { name: 'x' } });
    expect((await moderateAll(m, {})).body).toMatchObject({ changed: 1, skipped: 0 });
  });
});

// ---- 2. settings and form: compare-and-set ------------------------------------------

describe('map settings and the form are saved only over what was loaded', () => {
  const meta = async (m: M) => (await j(await h.getCollectionMeta(env, req('GET', `/collections/${m.id}`, m.admin), m.id))).body;
  const patch = async (m: M, body: Record<string, unknown>) => j(await h.editCollection(env, req('PATCH', `/collections/${m.id}`, m.admin, body), m.id));
  const form = async (m: M, body: Record<string, unknown>) => j(await h.editForm(env, req('PATCH', `/collections/${m.id}/fields`, m.admin, body), m.id, defer));
  const FIELDS = [{ key: 'name', label: 'Name', type: 'text', required: true }, { key: 'kind', label: 'Kind', type: 'text' }];

  it('the settings carry a settings_rev; a save with it succeeds and returns the new one', async () => {
    const m = await makeMap(env);
    const before = await meta(m);
    expect(before.settings_rev).toMatch(/^[0-9a-f]{16,}$/);
    const r = await patch(m, { name: 'Ward trees 2', base_rev: before.settings_rev });
    expect(r.status).toBe(200);
    expect(r.body.settings_rev).toBe((await meta(m)).settings_rev);
    expect(r.body.settings_rev).not.toBe(before.settings_rev);
  });

  it('a second tab saving over an older load answers 409 and changes nothing', async () => {
    const m = await makeMap(env);
    const loaded = (await meta(m)).settings_rev;
    expect((await patch(m, { name: 'From tab one', base_rev: loaded })).status).toBe(200);
    const r = await patch(m, { purpose: 'From tab two', base_rev: loaded });
    expect(r.status).toBe(409);
    expect(r.body.error).toMatch(/changed since you opened/);
    expect(r.body.error).not.toMatch(/—|catalog/i);
    expect((await meta(m)).purpose).toBe('Street trees');
  });

  it('a form save changes the settings rev too (both write the same settings)', async () => {
    const m = await makeMap(env);
    const loaded = (await meta(m)).settings_rev;
    const f = await form(m, { fields: FIELDS, base_rev: loaded });
    expect(f.status).toBe(200);
    expect((await patch(m, { name: 'Stale', base_rev: loaded })).status).toBe(409);
    expect((await form(m, { fields: FIELDS, base_rev: loaded })).status).toBe(409);
    expect((await form(m, { fields: FIELDS, base_rev: f.body.settings_rev })).status).toBe(200);
  });

  it('a new point does not change the settings rev', async () => {
    const m = await makeMap(env, { moderation: 0 });
    const loaded = (await meta(m)).settings_rev;
    await add(m);
    expect((await patch(m, { name: 'Still fine', base_rev: loaded })).status).toBe(200);
  });

  it('without base_rev the save goes through as before (bharatlas MCP edit_map)', async () => {
    const m = await makeMap(env);
    await patch(m, { name: 'One' });
    expect((await patch(m, { name: 'Two' })).status).toBe(200);
    expect((await form(m, { fields: FIELDS })).status).toBe(200);
  });

  it('a change landing between the read and the write is not overwritten', async () => {
    const m = await makeMap(env);
    // Another save commits while this one is between its read and its write.
    const real = env.DB.prepare.bind(env.DB);
    let once = true;
    env.DB.prepare = ((sql: string) => {
      if (once && /^UPDATE collections SET/.test(sql.trim())) {
        once = false;
        env.DB.raw.exec(`UPDATE collections SET purpose = 'Saved by the other tab'`);
      }
      return real(sql);
    }) as typeof env.DB.prepare;
    const r = await patch(m, { name: 'Mine' });
    expect(r.status).toBe(409);
    expect((await meta(m)).purpose).toBe('Saved by the other tab');
  });

  it('base_rev must be text', async () => {
    const m = await makeMap(env);
    expect((await patch(m, { name: 'x y z', base_rev: 5 })).status).toBe(400);
  });
});

// ---- 3. create: idempotent with a client key --------------------------------------

describe('a create sent again (its reply lost) returns the same map', () => {
  const KEY = 'wizard-run-abcdef0123456789';
  const create = async (key?: unknown) => j(await createMap(env, { extra: key === undefined ? {} : { client_key: key } }));

  it('same key: no second map, new links that work, the old ones still work', async () => {
    const first = await create(KEY);
    const again = await create(KEY);
    expect(again.status).toBe(200);
    expect(again.body.id).toBe(first.body.id);
    expect(count('SELECT COUNT(*) AS n FROM collections')).toBe(1);
    expect(Object.keys(again.body.links)).toEqual(['edit', 'admin', 'view']);
    expect(again.body.tokens.admin).not.toBe(first.body.tokens.admin);
    for (const t of [first.body.tokens.admin, again.body.tokens.admin]) {
      expect((await h.getCollectionMeta(env, req('GET', `/collections/${first.body.id}`, t), first.body.id)).status).toBe(200);
    }
  });

  it('stores only a hash of the key', async () => {
    await create(KEY);
    const row = env.DB.raw.prepare('SELECT client_key_hash FROM collections').get() as { client_key_hash: string };
    expect(row.client_key_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(row.client_key_hash).not.toContain(KEY);
  });

  it('a repeat does not spend the daily create limit', async () => {
    for (let i = 0; i < 5; i++) expect((await create(`${KEY}-${i}`)).status).toBe(200);
    expect((await create(`${KEY}-0`)).status).toBe(200);
    expect((await create(`${KEY}-new`)).status).toBe(429);
  });

  it('a day after the map was made, the key makes no more links', async () => {
    const first = await create(KEY);
    const links = count('SELECT COUNT(*) AS n FROM collection_tokens');
    env.DB.raw.prepare('UPDATE collections SET created_at = ?').run(new Date(Date.now() - 25 * 3_600_000).toISOString());
    const late = await create(KEY);
    expect(late.status).toBe(409);
    expect(late.body.error).toMatch(/more than a day ago/);
    expect(JSON.stringify(late.body)).not.toContain(first.body.id);
    expect(count('SELECT COUNT(*) AS n FROM collection_tokens')).toBe(links);
    expect(count('SELECT COUNT(*) AS n FROM collections')).toBe(1);
  });

  it('two repeats racing past the lookup still make one map', async () => {
    const [a, b] = await Promise.all([create(KEY), create(KEY)]);
    expect(a.body.id).toBe(b.body.id);
    expect(count('SELECT COUNT(*) AS n FROM collections')).toBe(1);
  });

  it('different keys or no key make different maps; a malformed key is refused', async () => {
    expect((await create(KEY)).body.id).not.toBe((await create(`${KEY}-2`)).body.id);
    expect((await create()).status).toBe(200);
    expect(count('SELECT COUNT(*) AS n FROM collections')).toBe(3);
    for (const bad of ['short', 'has space in it 1234', 7, 'x'.repeat(65)]) expect((await create(bad)).status).toBe(400);
  });
});

// ---- 4. publish: a repeat returns the same submission -------------------------------

describe('a publish sent again returns the submission it made', () => {
  const publish = async (m: M) => {
    const r = await j(await h.publish(env, req('POST', `/collections/${m.id}/publish`, m.admin, {}), m.id, defer));
    await settle();
    return r;
  };
  const mapWithAPoint = async () => { const m = await makeMap(env, { moderation: 0 }); await add(m); return m; };

  it('nothing new since vN: the same submission and version, with a new admin token that works', async () => {
    const m = await mapWithAPoint();
    const first = await publish(m);
    const again = await publish(m);
    expect(again.status).toBe(200);
    expect(again.body).toMatchObject({ version: 1, submission_id: first.body.submission_id, unchanged: true, status: 'pending' });
    expect(again.body.message).toMatch(/Nothing new since v1/);
    expect(again.body.message).not.toMatch(/—|catalog/i);
    expect(again.body.admin_token).toMatch(/^adm_/);
    expect(again.body.admin_token).not.toBe(first.body.admin_token);
    expect(count('SELECT COUNT(*) AS n FROM submissions')).toBe(1);
    expect(count('SELECT COUNT(*) AS n FROM submission_tokens WHERE submission_id = ? AND is_active = 1', first.body.submission_id)).toBe(2);
  });

  it('two publishes at once: the version clash is a 409 asking to try again, not a 500', async () => {
    const m = await mapWithAPoint();
    const [a, b] = await Promise.all([publish(m), publish(m)]);
    const statuses = [a.status, b.status].sort();
    expect(statuses).toEqual([200, 409]);
    const lost = a.status === 409 ? a : b;
    expect(lost.body.error).toBe('Already publishing this map. Try again in a moment.');
    expect(count('SELECT COUNT(*) AS n FROM publications')).toBe(1);
  });
});

// ---- 5. photos and delete: D1 first, files after ------------------------------------

describe('a point and its photo rows change together, before the files go', () => {
  const FIELDS = [{ key: 'pic', label: 'Photo', type: 'photo', max_photos: 2 }, { key: 'name', label: 'Name', type: 'text' }];
  let k = 0;
  const upload = async (m: M) => (await j(await ph.uploadPhoto(env, req('POST', `/collections/${m.id}/photos`, m.edit, JPEG, { 'x-client-id': `client-photo-${++k}-xxxxxxxx` }), m.id))).body.id as string;
  const photoRows = (recordId: string) => (env.DB.raw.prepare('SELECT id FROM collect_photos WHERE record_id = ?').all(recordId) as { id: string }[]).map((r) => r.id);

  it('swapping a photo: the record and photo rows commit, then the old file is deleted', async () => {
    const m = await makeMap(env, { moderation: 0, fields: FIELDS });
    const [p1, p2] = [await upload(m), await upload(m)];
    const a = await add(m, { pic: [p1] });
    const r = await edit(a.body.id, a.body.edit_token, { properties: { pic: [p2] } });
    await settle();
    expect(r.status).toBe(200);
    expect(photoRows(a.body.id)).toEqual([p2]);
    const left = env.DB.raw.prepare('SELECT r2_key FROM collect_photos').all() as { r2_key: string }[];
    expect([...objects.keys()]).toEqual(left.map((r) => r.r2_key)); // the new photo's file only
  });

  it('a failed file delete leaves the point consistent (rows gone, failure logged)', async () => {
    const m = await makeMap(env, { moderation: 0, fields: FIELDS });
    const [p1, p2] = [await upload(m), await upload(m)];
    const a = await add(m, { pic: [p1] });
    failDelete = true;
    const err = vi.spyOn(console, 'error').mockImplementation(() => {});
    const r = await edit(a.body.id, a.body.edit_token, { properties: { pic: [p2] } });
    await settle();
    expect(r.status).toBe(200);
    expect(JSON.parse(rowOf(a.body.id).properties).pic).toEqual([p2]);
    expect(photoRows(a.body.id)).toEqual([p2]);
    expect(err.mock.calls.flat().join(' ')).toMatch(/collect bg/);
  });

  it('a stale edit (409) changes neither the point nor its photos', async () => {
    const m = await makeMap(env, { moderation: 0, fields: FIELDS });
    const [p1, p2] = [await upload(m), await upload(m)];
    const a = await add(m, { pic: [p1] });
    const real = env.DB.batch.bind(env.DB);
    env.DB.batch = (async (stmts: never[]) => {
      env.DB.raw.exec(`UPDATE records SET rev = rev + 1`); // another edit commits first
      env.DB.batch = real;
      return real(stmts);
    }) as typeof env.DB.batch;
    const r = await edit(a.body.id, a.body.edit_token, { properties: { pic: [p2] } });
    await settle();
    expect(r.status).toBe(409);
    expect(JSON.parse(rowOf(a.body.id).properties).pic).toEqual([p1]);
    expect(photoRows(a.body.id)).toEqual([p1]);
    const kept = env.DB.raw.prepare('SELECT r2_key FROM collect_photos WHERE id = ?').get(p1) as { r2_key: string };
    expect(objects.has(kept.r2_key)).toBe(true);
  });

  it('delete removes the record and its photo rows together, then the files; a second delete is 404', async () => {
    const m = await makeMap(env, { moderation: 0, fields: FIELDS });
    const p1 = await upload(m);
    const a = await add(m, { pic: [p1] });
    const del = async () => j(await h.deleteRecordHandler(env, req('DELETE', `/records/${a.body.id}`, a.body.edit_token), a.body.id, defer));
    const r = await del();
    await settle();
    expect(r.status).toBe(200);
    expect(count('SELECT COUNT(*) AS n FROM records')).toBe(0);
    expect(count('SELECT COUNT(*) AS n FROM collect_photos')).toBe(0);
    expect(objects.size).toBe(0);
    const again = await del();
    expect(again.status).toBe(404);
    expect(again.body.error).toBe('already deleted');
  });

  it('a delete whose file delete fails still deletes the point', async () => {
    const m = await makeMap(env, { moderation: 0, fields: FIELDS });
    const a = await add(m, { pic: [await upload(m)] });
    failDelete = true;
    const r = await h.deleteRecordHandler(env, req('DELETE', `/records/${a.body.id}`, m.admin), a.body.id, defer);
    await settle();
    expect(r.status).toBe(200);
    expect(count('SELECT COUNT(*) AS n FROM records')).toBe(0);
  });

  it('a delete with the wrong token is still 401', async () => {
    const m = await makeMap(env, { moderation: 0, fields: FIELDS });
    const a = await add(m);
    expect((await h.deleteRecordHandler(env, req('DELETE', `/records/${a.body.id}`, 'rec_wrong'), a.body.id, defer)).status).toBe(401);
  });
});
