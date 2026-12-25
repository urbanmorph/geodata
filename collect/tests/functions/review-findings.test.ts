// Faults a review found in December 2026: a lost reply, a repeat, or an edit
// that quietly lost a link, an answer, a photo, a place or a correction.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, makeMap, type MapOpts } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import * as ph from '../../functions/lib/photos';
import * as ai from '../../functions/lib/ai';
import type { Env } from '../../functions/types';

const FORM = [{ key: 'name', label: 'Name', type: 'text', required: true }, { key: 'phone', label: 'Phone', type: 'text' }];
const WITH_PHOTO = [FORM[0], { key: 'pic', label: 'Photo', type: 'photo', max_photos: 2 }];
const HERE = { type: 'Point', coordinates: [77.59, 12.97] };
const MUMBAI = { type: 'Point', coordinates: [72.87, 19.07] };
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 4, 0, 0, 0xff, 0xd9]);

let env: Env & { DB: ReturnType<typeof sqliteD1> };
beforeEach(() => {
  const objects = new Map<string, unknown>();
  env = {
    DB: sqliteD1(), LOCATE_ORIGIN: 'http://locate.stub',
    R2: {
      put: async (k: string, b: string | ArrayBuffer | Uint8Array) => { objects.set(k, b); return { key: k, size: typeof b === 'string' ? new TextEncoder().encode(b).byteLength : b.byteLength }; }, head: async (k: string) => (objects.has(k) ? {} : null),
      get: async (k: string) => (objects.has(k) ? { arrayBuffer: async () => JPEG.slice().buffer } : null),
      delete: async (ks: string | string[]) => { for (const k of [ks].flat()) objects.delete(k); },
    } as unknown as R2Bucket,
  } as typeof env;
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 }));
  vi.spyOn(console, 'log').mockImplementation(() => {});
});

type Map_ = Awaited<ReturnType<typeof makeMap>>;
const one = (sql: string, ...a: unknown[]) => env.DB.raw.prepare(sql).get(...(a as string[])) as Record<string, any>;
const map = (o: MapOpts = {}) => makeMap(env, { fields: FORM, moderation: 0, ...o });
const add = async (m: Map_, properties: unknown, geometry: unknown = HERE) =>
  (await j(await h.addRecord(env, req('POST', `/collections/${m.id}/records`, m.admin, { geometry, properties }), m.id))).body.id as string;
const edit = async (m: Map_, id: string, body: unknown) => j(await h.editRecord(env, req('PATCH', `/records/${id}`, m.admin, body), id));
let shot = 0;
const photo = async (m: Map_) => (await j(await ph.uploadPhoto(env, req('POST', `/collections/${m.id}/photos`, m.edit, JPEG,
  { 'x-client-id': `client-photo-number-${++shot}-xxxx`, 'x-photo-meta': '{"source":"camera"}' }), m.id))).body.id as string;

describe('replacing the admin link', () => {
  const NEXT = `adm_${'n'.repeat(32)}`;
  const swap = async (m: Map_, token: string, new_token?: string) =>
    j(await h.replaceAdminLink(env, req('POST', `/collections/${m.id}/admin-link`, token, new_token ? { new_token } : undefined), m.id));

  it('a repeat after a lost reply gives the same new link, not a refusal', async () => {
    const m = await map();
    const first = await swap(m, m.admin, NEXT);
    expect(first.body).toMatchObject({ permission: 'admin', token: NEXT });
    const again = await swap(m, m.admin, NEXT); // the reply was lost; the old link is off by now
    expect(again).toEqual(first);
    expect(one("SELECT COUNT(*) n FROM collection_tokens WHERE permission = 'admin' AND is_active = 1").n).toBe(1);
  });
  it('two at once: one wins, and the loser is told, never handed a dead link', async () => {
    const m = await map();
    const other = `adm_${'o'.repeat(32)}`;
    const both = await Promise.all([swap(m, m.admin, NEXT), swap(m, m.admin, other)]);
    expect(both.map((r) => r.status).sort()).toEqual([200, 401]);
    const won = both.find((r) => r.status === 200)!.body.token;
    expect((await h.listTokens(env, req('GET', `/collections/${m.id}/tokens`, won), m.id)).status).toBe(200);
  });
  it('the same request twice at once: both get the new link', async () => {
    const m = await map();
    const both = await Promise.all([swap(m, m.admin, NEXT), swap(m, m.admin, NEXT), swap(m, m.admin, NEXT)]);
    expect(both.map((r) => r.status)).toEqual([200, 200, 200]);
    expect(one("SELECT COUNT(*) n FROM collection_tokens WHERE permission = 'admin' AND is_active = 1").n).toBe(1);
  });
  it('the link in use is no replacement for itself', async () => {
    const m = await map();
    expect((await swap(m, m.admin, NEXT)).status).toBe(200);
    expect((await swap(m, NEXT, NEXT)).status).toBe(400);
  });
  it('a new link of the wrong shape, or another map, is refused and changes nothing', async () => {
    const m = await map();
    for (const bad of ['adm_short', `edt_${'n'.repeat(32)}`]) expect((await swap(m, m.admin, bad)).status).toBe(400);
    const b = await map();
    expect((await swap(b, b.admin, NEXT)).status).toBe(200);
    expect((await swap(m, 'adm_nottherightoneatallxxxxxxxxxxxxx', NEXT)).status).toBe(401);
    expect((await swap(m, m.admin)).status).toBe(200); // the old link still worked
  });
});

describe('importing the same file again', () => {
  const run = async (m: Map_, name = 'Kiosk') => (await j(await h.importRecords(env, req('POST', `/collections/${m.id}/import`, m.admin,
    { source: 'x', rights_confirmed: true, records: [{ client_id: 'a1', geometry: HERE, properties: { name, phone: '98450' } }] }), m.id))).body;
  const hide = (m: Map_) => h.editForm(env, req('PATCH', `/collections/${m.id}/fields`, m.admin, { fields: [FORM[0], { ...FORM[1], deleted: true }] }), m.id);
  const props = () => JSON.parse(one('SELECT properties FROM records').properties);

  it('keeps the answers in fields hidden since, and counts the row as unchanged', async () => {
    const m = await map();
    await run(m);
    expect((await hide(m)).status).toBe(200);
    expect(await run(m)).toMatchObject({ added: 0, updated: 0, unchanged: 1 });
    expect(props()).toEqual({ name: 'Kiosk', phone: '98450' });
  });
  it('a corrected row is updated and still keeps them', async () => {
    const m = await map();
    await run(m);
    await hide(m);
    expect(await run(m, 'Kiosk 2')).toMatchObject({ updated: 1 });
    expect(props()).toEqual({ name: 'Kiosk 2', phone: '98450' });
    expect(await run(m, 'Kiosk 2')).toMatchObject({ unchanged: 1 });
  });
});

describe('moving a point', () => {
  const ctx = (id: string) => one('SELECT admin_ctx FROM records WHERE id = ?', id).admin_ctx;
  const place = (district: string) => new Response(JSON.stringify({ results: { admin: [{ level: 'district', feature: { properties: { dtname: district } } }] } }));

  it('drops the old district when the new one cannot be looked up', async () => {
    const m = await map();
    const id = await add(m, { name: 'A' });
    env.DB.raw.prepare('UPDATE records SET admin_ctx = ? WHERE id = ?').run('{"district":"Bengaluru Urban"}', id);
    expect((await edit(m, id, { geometry: HERE })).status).toBe(200); // sent, but not moved
    expect(ctx(id)).toContain('Bengaluru');
    expect((await edit(m, id, { geometry: MUMBAI })).status).toBe(200);
    expect(ctx(id)).toBeNull();
  });
  it('an older lookup that ends last does not put the old district back', async () => {
    const m = await map();
    const id = await add(m, { name: 'A' });
    let slow!: (r: Response) => void;
    vi.stubGlobal('fetch', (u: string) => (String(u).includes('lng=72.87') ? new Promise<Response>((r) => { slow = r; }) : Promise.resolve(new Response('{}', { status: 503 }))));
    const first = edit(m, id, { geometry: MUMBAI });
    await vi.waitFor(() => expect(slow).toBeTruthy());
    await edit(m, id, { geometry: { type: 'Point', coordinates: [80.27, 13.08] } });
    slow(place('Mumbai'));
    await first;
    expect(ctx(id)).toBeNull();
  });
});

describe('photos', () => {
  it('a refused claim leaves the photos the point already had', async () => {
    const m = await map({ fields: WITH_PHOTO });
    const [mine, taken] = [await photo(m), await photo(m)];
    const a = await add(m, { name: 'A', pic: [mine] });
    await add(m, { name: 'B', pic: [taken] });
    expect(await ph.claimPhotos(env, a, [mine, taken])).toBe(false);
    expect(one('SELECT record_id FROM collect_photos WHERE id = ?', mine).record_id).toBe(a);
  });

  const NOTES = JSON.stringify({ status: 'done', description: 'A blue pump', review: 'accepted' });
  const notes = (id: string) => JSON.parse(one('SELECT ai FROM records WHERE id = ?', id).ai);
  it('a changed first photo drops the notes about the old one and asks again', async () => {
    const m = await map({ fields: WITH_PHOTO, mode: 'form_ai' });
    const [old, extra] = [await photo(m), await photo(m)];
    const id = await add(m, { name: 'A', pic: [old] });
    env.DB.raw.prepare('UPDATE records SET ai = ? WHERE id = ?').run(NOTES, id);
    await edit(m, id, { properties: { name: 'B', pic: [old, extra] } });
    expect(notes(id).description).toBe('A blue pump'); // still about the first photo
    await edit(m, id, { properties: { name: 'B', pic: [extra] } });
    expect(notes(id).review).toBeUndefined();
    expect(['queued', 'waiting']).toContain(notes(id).status);
  });
  it('a removed photo takes its notes with it', async () => {
    const m = await map({ fields: WITH_PHOTO, mode: 'form_ai' });
    const id = await add(m, { name: 'A', pic: [await photo(m)] });
    env.DB.raw.prepare('UPDATE records SET ai = ? WHERE id = ?').run(NOTES, id);
    await edit(m, id, { properties: { name: 'A' } });
    expect(one('SELECT ai FROM records WHERE id = ?', id).ai).toBeNull();
  });
  const TWO = [FORM[0], { key: 'p1', label: 'Old photo', type: 'photo', max_photos: 2 }, { key: 'p2', label: 'Photo', type: 'photo', max_photos: 2 }];
  const hideP1 = (m: Map_) => h.editForm(env, req('PATCH', `/collections/${m.id}/fields`, m.admin, { fields: [TWO[0], { ...TWO[1], deleted: true }, TWO[2]] }), m.id);
  const reply = async () => ({ response: { description: 'a pump', tags: [], answers: {} } });
  it('the model is never shown a photo in a hidden field', async () => {
    const m = await map({ fields: TWO, mode: 'form_ai' });
    const [hidden, seen] = [await photo(m), await photo(m)];
    const both = await add(m, { name: 'A', p1: [hidden], p2: [seen] });
    const only = await add(m, { name: 'B', p1: [await photo(m)] });
    expect((await hideP1(m)).status).toBe(200);
    env.DB.raw.prepare(`UPDATE records SET ai = '{"status":"queued"}'`).run();
    const get = vi.spyOn(env.R2, 'get');
    const run = vi.fn(reply);
    for (const id of [both, only]) await ai.runAi({ ...env, AI: { run } } as unknown as Env, id);
    expect(run).toHaveBeenCalledTimes(1);
    expect(get.mock.calls.map(([k]) => String(k)).filter((k) => k.includes(hidden))).toEqual([]);
    expect(notes(both).description).toBe('a pump');
    expect(one('SELECT ai FROM records WHERE id = ?', only).ai).toBeNull(); // nothing left to describe: not queued for ever
  });
  /** A database where `then` runs just before the first statement matching `sql`. */
  const before = (sql: RegExp, then: () => Promise<unknown>): Env => {
    let done = false;
    return { ...env, DB: new Proxy(env.DB, { get: (t, k) => k !== 'prepare' ? Reflect.get(t, k) : (q: string) => {
      const wrap = (s: any): any => new Proxy(s, { get: (o, p) => p === 'bind' ? (...a: unknown[]) => wrap(o.bind(...a))
        : p === 'run' ? async () => { if (!done && sql.test(q)) { done = true; await then(); } return o.run(); }
        : typeof o[p] === 'function' ? o[p].bind(o) : o[p] });
      return wrap(t.prepare(q));
    } }) } as Env;
  };
  it('a run that read the point before its photos changed does not write about the old one', async () => {
    const m = await map({ fields: WITH_PHOTO, mode: 'form_ai' });
    const [a, b] = [await photo(m), await photo(m)];
    const id = await add(m, { name: 'A', pic: [a, b] });
    env.DB.raw.prepare(`UPDATE records SET ai = '{"status":"queued"}' WHERE id = ?`).run(id);
    const run = vi.fn(reply);
    const late = before(/'running', '\$\.since'/, () => edit(m, id, { properties: { name: 'A', pic: [b, a] } }));
    await ai.runAi({ ...late, AI: { run } } as unknown as Env, id);
    expect(run).not.toHaveBeenCalled();
    expect(notes(id).description).toBeUndefined();
  });
  it.each(['accept', 'discard'])('%s, while the photo is replaced, does not bring the old notes back', async (action) => {
    const m = await map({ fields: WITH_PHOTO, mode: 'form_ai' });
    const [old, next] = [await photo(m), await photo(m)];
    const id = await add(m, { name: 'A', pic: [old] });
    env.DB.raw.prepare('UPDATE records SET ai = ? WHERE id = ?').run('{"status":"done","description":"the old photo"}', id);
    const late = before(/^UPDATE records SET ai = \?/, () => edit(m, id, { properties: { name: 'A', pic: [next] } }));
    const res = await ai.reviewAi(late, req('POST', `/records/${id}/ai`, m.admin, { action }), id);
    // Accepting writes the notes with the answers, in one step, so there is no gap for the edit to land in.
    if (action === 'accept') expect([res.status, notes(id).review, JSON.parse(one('SELECT properties FROM records WHERE id = ?', id).properties).pic]).toEqual([200, 'accepted', [old]]);
    else expect([res.status, notes(id).description]).toEqual([409, undefined]);
  });
  it('notes written about the old photo while it was being replaced are not kept', async () => {
    const m = await map({ fields: WITH_PHOTO, mode: 'form_ai' });
    const [old, next] = [await photo(m), await photo(m)];
    const id = await add(m, { name: 'A', pic: [old] });
    env.DB.raw.prepare(`UPDATE records SET ai = '{"status":"queued"}' WHERE id = ?`).run(id);
    let answer!: (v: unknown) => void;
    const run = vi.fn(() => new Promise((r) => { answer = r; }));
    const going = ai.runAi({ ...env, AI: { run } } as unknown as Env, id);
    await vi.waitFor(() => expect(run).toHaveBeenCalled());
    await edit(m, id, { properties: { name: 'A', pic: [next] } }); // no model here, so the new notes wait
    answer({ response: { description: 'the old photo', tags: [], answers: {} } });
    await going;
    expect(notes(id).description).toBeUndefined();
  });
});

describe('publishing again', () => {
  const publish = async (m: Map_) => j(await h.publish(env, req('POST', `/collections/${m.id}/publish`, m.admin, {}), m.id));
  it('a corrected name or description goes out as a new version; nothing changed does not', async () => {
    const m = await map({ name: 'Ward trees' });
    await add(m, { name: 'A' });
    const v1 = await publish(m);
    expect(v1.body, JSON.stringify(v1.body)).toMatchObject({ version: 1 });
    expect((await publish(m)).body).toMatchObject({ version: 1, unchanged: true });
    env.DB.raw.prepare('UPDATE collections SET name = ? WHERE id = ?').run('Ward 12 trees', m.id);
    const v2 = await publish(m);
    expect(v2.body.version).toBe(2);
    expect(one('SELECT name FROM submissions WHERE id = ?', v2.body.submission_id).name).toBe('Ward 12 trees');
    expect((await publish(m)).body).toMatchObject({ version: 2, unchanged: true });
  });
});
