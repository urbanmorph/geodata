// Defence in depth for the two secrets collect relies on (audit 2026-12-12, B2/B3).
// A missing TURNSTILE_SECRET must not switch captcha off outside local dev, and a
// missing IP_SALT is reported the way web reports it (shared ipSalt helper).
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { sqliteD1 } from '../../../web/tests/helpers/sqlite-d1';
import { j, makeMap } from './helpers/api';
import * as h from '../../functions/lib/handlers';
import { collectIpHash } from '../../functions/lib/reuse';
import type { Env } from '../../functions/types';

let env: Env;
const point = { type: 'Point', coordinates: [77.59, 12.97] };
const NEW_MAP = {
  name: 'Ward trees', purpose: 'Street trees', license: 'CC-BY-4.0',
  schema_doc: { version: 1, geometry: ['point'], fields: [{ key: 'name', label: 'Name', type: 'text', required: true }] },
};

/** A JSON POST to the given origin (the host decides whether captcha may be skipped). */
const post = (origin: string, path: string, body: unknown, token = '') => new Request(`${origin}/api/collect/v1${path}`, {
  method: 'POST',
  headers: { 'content-type': 'application/json', ...(token ? { authorization: `Bearer ${token}` } : {}) },
  body: JSON.stringify({ ...(body as object), turnstile_token: 'tok' }),
});
const count = async (table: string) => ((await env.DB.prepare(`SELECT COUNT(*) AS n FROM ${table}`).first()) as { n: number }).n;

beforeEach(() => {
  env = { DB: sqliteD1(), R2: {} as R2Bucket, LOCATE_ORIGIN: 'http://locate.stub' };
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 503 })); // no network in tests
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('Turnstile with no TURNSTILE_SECRET', () => {
  it('refuses a new map on a public host with a 503, and saves nothing', async () => {
    const err = vi.spyOn(console, 'error').mockImplementation(() => {});
    const r = await j(await h.createCollection(env, post('https://collect.bharatlas.com', '/collections', NEW_MAP)));
    expect(r.status).toBe(503);
    expect(r.body.error).toMatch(/captcha is not configured/i);
    expect(await count('collections')).toBe(0);
    expect(err.mock.calls.flat().join(' ')).toMatch(/TURNSTILE_SECRET is not set/);
  });

  it('refuses a new point on a public host with a 503, and saves nothing', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const m = await makeMap(env, { moderation: 0 }); // made on the local test origin
    const r = await j(await h.addRecord(env, post('https://collect.bharatlas.com', `/collections/${m.id}/records`,
      { geometry: point, properties: { name: 'Neem' } }, m.edit), m.id));
    expect(r.status).toBe(503);
    expect(r.body.error).toMatch(/captcha is not configured/i);
    expect(await count('records')).toBe(0);
  });

  it('still skips captcha in local dev (localhost, 127.0.0.1)', async () => {
    for (const origin of ['http://localhost:8789', 'http://127.0.0.1:8788']) {
      expect((await h.createCollection(env, post(origin, '/collections', NEW_MAP))).status).toBe(200);
    }
  });
});

describe('Turnstile with a TURNSTILE_SECRET', () => {
  it('verifies on every host, localhost included', async () => {
    env.TURNSTILE_SECRET = 'secret-for-test';
    // fetch (siteverify) answers 503: verification fails, so both are refused.
    for (const origin of ['https://collect.bharatlas.com', 'http://localhost:8789']) {
      expect((await h.createCollection(env, post(origin, '/collections', NEW_MAP))).status).toBe(403);
    }
    vi.stubGlobal('fetch', async () => Response.json({ success: true }));
    expect((await h.createCollection(env, post('https://collect.bharatlas.com', '/collections', NEW_MAP))).status).toBe(200);
  });
});

describe('IP salt', () => {
  const r = () => new Request('https://collect.bharatlas.com/x', { headers: { 'cf-connecting-ip': '203.0.113.7' } });

  it('reports a missing IP_SALT in the Worker log, as web does', async () => {
    vi.resetModules(); // ipSalt reports once per isolate: start from a fresh one
    const fresh = await import('../../functions/lib/reuse');
    const err = vi.spyOn(console, 'error').mockImplementation(() => {});
    await fresh.collectIpHash(r(), env);
    expect(err.mock.calls.flat().join(' ')).toMatch(/IP_SALT is not set/);
  });

  it('uses IP_SALT when set, quietly, and it changes the hash', async () => {
    const err = vi.spyOn(console, 'error').mockImplementation(() => {});
    const salted = await collectIpHash(r(), { ...env, IP_SALT: 'a-real-salt' });
    expect(err).not.toHaveBeenCalled();
    expect(salted).not.toBe(await collectIpHash(r(), env));
  });
});
