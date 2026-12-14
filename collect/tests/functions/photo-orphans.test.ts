// A photo's row goes into D1 before its file goes to R2 (Dec 2026 audit). The
// other way round, a Worker stopped between the two left a file in R2 that no
// row pointed at, so no cleanup could ever find it. Now:
//   - a failed file write takes its row back out (nothing left behind)
//   - a stop between the two leaves a row with no file, unclaimed, which the
//     phone's retry (same client id) fills in, and the orphan purge clears
//   - the file written is checked against the size limit after its EXIF is set
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, makeMap } from './helpers/api';
import * as ph from '../../functions/lib/photos';
import type { Env } from '../../functions/types';

type TestEnv = Env & { DB: ReturnType<typeof sqliteD1> };
let env: TestEnv;
let objects: Map<string, Uint8Array>;
let failPut: Error | null;
let rowsAtPut: number[];

const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 4, 0, 0, 0xff, 0xd9]);
const CLIENT = 'client-photo-0000000001';
const count = () => (env.DB.raw.prepare('SELECT COUNT(*) AS n FROM collect_photos').get() as { n: number }).n;
const upload = async (m: { id: string; edit: string }, body = JPEG, meta?: Record<string, unknown>) =>
  j(await ph.uploadPhoto(env, req('POST', `/collections/${m.id}/photos`, m.edit, body, {
    'x-client-id': CLIENT, ...(meta ? { 'x-photo-meta': JSON.stringify(meta) } : {}),
  }), m.id));
const photoMap = () => makeMap(env, { fields: [{ key: 'pic', label: 'Photo', type: 'photo' }] });

beforeEach(() => {
  objects = new Map();
  failPut = null;
  rowsAtPut = [];
  const r2 = {
    async put(key: string, body: Uint8Array) {
      rowsAtPut.push(count());
      if (failPut) throw failPut;
      objects.set(key, body);
      return { key };
    },
    async head(key: string) { return objects.has(key) ? { key } : null; },
    async delete(keys: string | string[]) { for (const k of [keys].flat()) objects.delete(k); },
  };
  env = { DB: sqliteD1(), R2: r2 as unknown as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' } as TestEnv;
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 }));
  vi.spyOn(console, 'log').mockImplementation(() => {});
  vi.spyOn(console, 'error').mockImplementation(() => {});
});

describe('uploading a photo', () => {
  it('writes the row before the file', async () => {
    const m = await photoMap();
    expect((await upload(m)).status).toBe(200);
    expect(rowsAtPut).toEqual([1]);
    expect(objects.size).toBe(1);
  });

  it('a failed file write takes the row back out and says to try again', async () => {
    const m = await photoMap();
    failPut = new Error('R2 put failed: network connection lost');
    const r = await upload(m);
    expect(r.status).toBe(500);
    expect(r.body.attempt_id).toMatch(/^att_/);
    expect(count()).toBe(0);
    expect(objects.size).toBe(0);
    failPut = null;
    expect((await upload(m)).status).toBe(200); // the retry starts afresh
    expect([count(), objects.size]).toEqual([1, 1]);
  });

  it('a row left without its file (the Worker stopped) is filled in by the retry', async () => {
    const m = await photoMap();
    const first = await upload(m);
    objects.clear(); // as if the Worker stopped after the row, before the file
    const again = await upload(m);
    expect(again.status).toBe(200);
    expect(again.body.id).toBe(first.body.id);
    expect(objects.size).toBe(1);
    expect(count()).toBe(1);
  });

  it('a retry of a photo already stored does not write the file again', async () => {
    const m = await photoMap();
    await upload(m);
    rowsAtPut = [];
    expect((await upload(m)).status).toBe(200);
    expect(rowsAtPut).toEqual([]);
  });

  it('checks the file it writes (EXIF added) against the size limit', async () => {
    const m = await photoMap();
    // Just under the limit as sent; the place written into it (placed) takes it over.
    const big = new Uint8Array(ph.MAX_PHOTO_BYTES - 4);
    big.set(JPEG.subarray(0, 4));
    const r = await upload(m, big, { lat: 12.97, lng: 77.59, placed: true });
    expect(r.status).toBe(413);
    expect(count()).toBe(0);
    expect(objects.size).toBe(0);
  });
});
