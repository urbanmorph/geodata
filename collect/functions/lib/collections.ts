// Maps: create, read the settings, edit the settings, and the home page's
// public counts.

import type { Env } from '../types';
import { bad, json, readJson, TooLarge } from './http';
import { generateToken, tokenPrefix, hashToken, firstVerified } from './tokens';
import { bearer, permissionFor, adminMap } from './auth';
import { checkCreateRate, checkKeyDayRate } from './ratelimit';
import { deferLog } from './collect-log';
import { nanoid, collectIpHash } from './reuse';
import * as db from './db';
import { validateNewCollection, validateCollectionEdit } from '../../src/schema/validate-collection';
import { mapUrl } from '../../src/map-path';
import { background, captchaRefusal, rejecter, type Defer } from './handler-kit';

// ---- POST /collections -----------------------------------------------------

// Programmatic-abuse gate: verify an X-API-Key (prefix lookup + constant-time
// hash compare, not revoked). Returns the key's id + daily limit + stored hash.
async function verifyApiKey(env: Env, key: string): Promise<{ id: string; daily_limit: number; hash: string } | null> {
  const r = await firstVerified(key, await db.apiKeysByPrefix(env.DB, tokenPrefix(key)), (x) => x.key_hash);
  return r ? { id: r.id, daily_limit: r.daily_limit, hash: r.key_hash } : null;
}

export async function createCollection(env: Env, req: Request, defer?: Defer): Promise<Response> {
  const ipHash = await collectIpHash(req, env);
  const reject = rejecter(defer, env, { event: 'create', ip_hash: ipHash });
  const body = await readJson(req);
  if (body instanceof TooLarge) return bad(413, body.error);
  if (!body) return bad(400, 'invalid JSON body');

  // Programmatic callers (MCP/REST) present an API key instead of Turnstile.
  const apiKey = req.headers.get('x-api-key');
  if (apiKey) {
    const k = await verifyApiKey(env, apiKey);
    if (!k) return reject(401, 'apiKey', 'invalid API key');
    if (!(await checkKeyDayRate(env.DB, k.hash, k.daily_limit))) return reject(429, 'rateLimit', `API key daily limit (${k.daily_limit}) reached`);
  } else {
    const noCaptcha = await captchaRefusal(env, req, body.turnstile_token, reject);
    if (noCaptcha) return noCaptcha;
    if (!(await checkCreateRate(env.DB, ipHash))) return reject(429, 'rateLimit', 'rate limit: 5 collections per day');
  }

  const v = validateNewCollection(body);
  if (!v.ok) return reject(400, 'schema', v.error, v.error);

  const moderation = body.moderation === 0 || body.moderation === false ? 0 : 1;
  const id = nanoid(10);
  const tokens = { admin: generateToken('admin'), edit: generateToken('edit'), view: generateToken('view') } as const;
  // The map and its three links in one transaction: a map is never left without them.
  const links = await Promise.all((Object.entries(tokens) as Array<['admin' | 'edit' | 'view', string]>).map(async ([permission, tok]) =>
    db.insertToken(env.DB, { collectionId: id, prefix: tokenPrefix(tok), hash: await hashToken(tok), permission }).stmt));
  await env.DB.batch([db.collectionInsert(env.DB, { id, ...v.value, moderation, ip_hash: ipHash }), ...links]);

  deferLog(defer, env.DB, { event: 'create', outcome: 'ok', collection_id: id, ip_hash: ipHash });
  const origin = new URL(req.url).origin;
  return json(200, {
    id,
    links: {
      edit: mapUrl(origin, id, 'edit', tokens.edit),
      admin: mapUrl(origin, id, 'admin', tokens.admin),
      view: mapUrl(origin, id, 'view', tokens.view),
    },
    tokens, // shown once
  });
}

// ---- GET /collections/:id --------------------------------------------------

export async function getCollectionMeta(env: Env, req: Request, id: string): Promise<Response> {
  const perm = await permissionFor(env.DB, id, bearer(req));
  if (!perm) return bad(401, 'unauthorised');
  const c = await db.getCollection(env.DB, id);
  if (!c) return bad(404, 'not found');
  const counts = await db.statusCounts(env.DB, id);
  return json(200, {
    id: c.id,
    name: c.name,
    description: c.description,
    purpose: c.purpose,
    license: c.license,
    data_year: c.data_year,
    status: c.status,
    moderation: c.moderation,
    schema: db.schemaOf(c),
    counts,
  });
}

// ---- GET /stats ------------------------------------------------------------
// Public aggregate counts for the home masthead. A Pages Function's response is
// not edge-cached on its own, so the answer is kept in this data centre's cache
// (caches.default) for five minutes: a visit doesn't count the whole table.
// No count of people: records keep only a daily IP hash, which is not a person.

const STATS_TTL_S = 300;

export async function getStats(env: Env, req?: Request, defer?: Defer): Promise<Response> {
  const cache = (globalThis as { caches?: { default?: Cache } }).caches?.default;
  const key = req ? new Request(new URL(req.url).origin + '/api/collect/v1/stats') : null;
  const hit = cache && key ? await cache.match(key) : undefined;
  if (hit) return hit;
  const row = (await env.DB.prepare(
    `SELECT
       (SELECT COUNT(*) FROM collections) AS maps,
       (SELECT COUNT(*) FROM records WHERE status = 'published') AS points,
       (SELECT COUNT(DISTINCT json_extract(admin_ctx, '$.state')) FROM records
          WHERE admin_ctx IS NOT NULL AND json_extract(admin_ctx, '$.state') IS NOT NULL) AS states`,
  ).first()) as { maps: number; points: number; states: number } | null;
  const res = new Response(
    JSON.stringify({ maps: row?.maps ?? 0, points: row?.points ?? 0, states: row?.states ?? 0 }),
    { status: 200, headers: { 'content-type': 'application/json', 'access-control-allow-origin': '*', 'cache-control': `public, max-age=${STATS_TTL_S}` } },
  );
  if (cache && key) await background(defer, 'stats cache', cache.put(key, res.clone()));
  return res;
}

// ---- PATCH /collections/:id ------------------------------------------------
// Admin "Edit map settings": name/description/purpose/data_year/category/basemap/
// reference_layer (+ licence only while the map has no records). Fields untouched.

export async function editCollection(env: Env, req: Request, id: string): Promise<Response> {
  const c = await adminMap(env, req, id);
  if (c instanceof Response) return c;
  const body = await readJson(req);
  if (body instanceof TooLarge) return bad(413, body.error);
  if (!body) return bad(400, 'invalid JSON body');

  const counts = await db.statusCounts(env.DB, id);
  const cur = db.schemaOf(c);
  const v = validateCollectionEdit(body, { hasRecords: counts.total > 0, currentLicense: c.license, schema: cur });
  if (!v.ok) return bad(400, v.error);

  let schemaDoc: string | undefined;
  if (Object.keys(v.value.schema).length) {
    for (const [k, val] of Object.entries(v.value.schema)) { if (val === null) delete cur[k]; else cur[k] = val; }
    schemaDoc = JSON.stringify(cur);
  }
  await db.updateCollection(env.DB, id, v.value.col, schemaDoc);
  return json(200, { ok: true });
}
