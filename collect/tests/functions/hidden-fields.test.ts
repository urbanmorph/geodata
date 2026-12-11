// A hidden field ("deleted": true on the form) is one rule everywhere: its data
// is never lost on a write, and it is not shown to anyone but the owner. The
// rule lives in src/schema/hidden.ts; this test checks that every place that
// reads or writes answers (list, publish, photo, record edit, notes review)
// hides and keeps the same fields.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, makeMap } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import * as ph from '../../functions/lib/photos';
import * as ai from '../../functions/lib/ai';
import { hiddenKeys, withoutHidden, keepHidden } from '../../src/schema/hidden';
import type { Field } from '../../src/schema/validate-record';
import type { Env } from '../../functions/types';

const FORM = [
  { key: 'name', label: 'Name', type: 'text', required: true },
  { key: 'phone', label: 'Phone', type: 'text' },
  { key: 'pic', label: 'Photo', type: 'photo', max_photos: 1 },
];
const HIDDEN_FORM = [FORM[0], { ...FORM[1], deleted: true }, { ...FORM[2], deleted: true }];

describe('the hidden-field rule (src/schema/hidden.ts)', () => {
  const fields = HIDDEN_FORM as Field[];
  it('hiddenKeys names the hidden fields', () => {
    expect([...hiddenKeys(fields)]).toEqual(['phone', 'pic']);
  });
  it('withoutHidden drops them from answers', () => {
    expect(withoutHidden({ name: 'A', phone: '1', pic: ['x'] }, fields)).toEqual({ name: 'A' });
  });
  it('keepHidden carries saved hidden values into new answers; new answers win', () => {
    expect(keepHidden({ name: 'A', phone: '1' }, { name: 'B' }, fields)).toEqual({ name: 'B', phone: '1' });
  });
});

describe('every place hides the same fields', () => {
  type TestEnv = Env & { DB: ReturnType<typeof sqliteD1> };
  let env: TestEnv;
  let objects: Map<string, Uint8Array>;
  const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 4, 0, 0, 0xff, 0xd9]);

  beforeEach(() => {
    objects = new Map();
    const r2 = {
      async put(key: string, body: ArrayBuffer | Uint8Array | string) {
        const bytes = typeof body === 'string' ? new TextEncoder().encode(body) : new Uint8Array(body as ArrayBuffer);
        objects.set(key, bytes);
        return { key, size: bytes.byteLength };
      },
      async get(key: string) {
        const b = objects.get(key);
        return b ? { body: b, arrayBuffer: async () => b.slice().buffer, httpMetadata: { contentType: 'image/jpeg' } } : null;
      },
      async delete(keys: string | string[]) { for (const k of [keys].flat()) objects.delete(k); },
    };
    env = { DB: sqliteD1(), R2: r2 as unknown as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' } as TestEnv;
    vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 }));
    vi.spyOn(console, 'log').mockImplementation(() => {});
  });

  /** A published point with a name, a phone and a photo, then phone and photo hidden. */
  async function hiddenPoint() {
    const m = await makeMap(env, { name: 'Shops', purpose: 'Shops', fields: FORM, moderation: 0 });
    const up = await j(await ph.uploadPhoto(env, req('POST', `/collections/${m.id}/photos`, m.edit, JPEG,
      { 'x-client-id': 'client-photo-hidden-xxxxxxxx', 'x-photo-meta': JSON.stringify({ lat: 12.97, lng: 77.59, source: 'camera' }) }), m.id));
    const photo = up.body.id as string;
    const add = await j(await h.addRecord(env, req('POST', `/collections/${m.id}/records`, m.admin,
      { geometry: { type: 'Point', coordinates: [77.59, 12.97] }, properties: { name: 'Kiosk', phone: '98450', pic: [photo] } }), m.id));
    expect(add.status).toBe(200);
    const edited = await h.editForm(env, req('PATCH', `/collections/${m.id}/fields`, m.admin, { fields: HIDDEN_FORM }), m.id);
    expect(edited.status).toBe(200);
    return { m, id: add.body.id as string, photo };
  }
  const saved = (id: string) => JSON.parse((env.DB.raw.prepare('SELECT properties FROM records WHERE id = ?').get(id) as { properties: string }).properties);

  it('list: shared links do not see them, the owner does', async () => {
    const { m } = await hiddenPoint();
    const shared = (await j(await h.listRecords(env, req('GET', `/collections/${m.id}/records`, m.view), m.id))).body.features[0].properties;
    expect(shared).not.toHaveProperty('phone');
    expect(shared).not.toHaveProperty('pic');
    expect(shared._photos).toEqual([]);
    const owner = (await j(await h.listRecords(env, req('GET', `/collections/${m.id}/records`, m.admin), m.id))).body.features[0].properties;
    expect(owner).toMatchObject({ name: 'Kiosk', phone: '98450' });
  });

  it('publish: not in the published file', async () => {
    const { m } = await hiddenPoint();
    expect((await h.publish(env, req('POST', `/collections/${m.id}/publish`, m.admin, {}), m.id)).status).toBe(200);
    const file = [...objects].find(([k]) => k.endsWith('.geojson'))![1];
    const props = JSON.parse(new TextDecoder().decode(file)).features[0].properties;
    expect(props.name).toBe('Kiosk');
    expect(props).not.toHaveProperty('phone');
    expect(props).not.toHaveProperty('pic');
  });

  it('photo: a photo in a hidden field stays private on a published point', async () => {
    const { m, photo } = await hiddenPoint();
    expect((await ph.getPhoto(env, req('GET', `/photos/${photo}`), photo)).status).toBe(401);
    expect((await ph.getPhoto(env, req('GET', `/photos/${photo}`, m.admin), photo)).status).toBe(200);
  });

  it('record edit: hidden values are kept', async () => {
    const { m, id, photo } = await hiddenPoint();
    expect((await h.editRecord(env, req('PATCH', `/records/${id}`, m.admin, { properties: { name: 'Kiosk 2' } }), id)).status).toBe(200);
    expect(saved(id)).toEqual({ name: 'Kiosk 2', phone: '98450', pic: [photo] });
  });

  it('notes review: hidden values are kept', async () => {
    const { m, id, photo } = await hiddenPoint();
    env.DB.raw.prepare('UPDATE records SET ai = ? WHERE id = ?').run(JSON.stringify({ status: 'done', answers: {} }), id);
    expect((await ai.reviewAi(env, req('POST', `/records/${id}/ai`, m.admin, { action: 'accept' }), id)).status).toBe(200);
    expect(saved(id)).toEqual({ name: 'Kiosk', phone: '98450', pic: [photo] });
  });

  it('no server file decides what is hidden on its own (they all use src/schema/hidden.ts)', () => {
    const dir = join(__dirname, '../../functions/lib');
    const own = readdirSync(dir).filter((f) => f.endsWith('.ts'))
      .filter((f) => /\.deleted\b/.test(readFileSync(join(dir, f), 'utf8')));
    expect(own).toEqual([]);
  });
});
