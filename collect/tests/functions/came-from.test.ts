// "Came from the challenge page" (owner, 2026-12-30): saved with a new map when the page is one we know, for the
// maintainer only: the map's own answers never carry it.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { req, j, makeMap } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import type { Env } from '../../functions/types';

let env: Env;
beforeEach(() => {
  env = { DB: sqliteD1(), R2: {} as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' };
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 })); // no network in tests
});
const saved = async () => ((await env.DB.prepare('SELECT came_from FROM collections').all()).results as { came_from: string | null }[]).map((r) => r.came_from);

describe('a new map made from the challenge page', () => {
  it('says so in the database, and nowhere else', async () => {
    const m = await makeMap(env, { extra: { came_from: 'challenge' } });
    expect(await saved()).toEqual(['challenge']);
    const meta = await j(await h.getCollectionMeta(env, req('GET', `/collections/${m.id}`, m.admin), m.id));
    expect(JSON.stringify(meta.body)).not.toContain('came_from');
  });
  it('keeps nothing it does not know, and never refuses the map over it', async () => {
    await makeMap(env, { extra: { came_from: 'x@example.org' } });
    await makeMap(env, {});
    expect(await saved()).toEqual([null, null]);
  });
});
