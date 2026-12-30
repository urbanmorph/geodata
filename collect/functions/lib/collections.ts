// Maps: create, read the settings, edit the settings, and the home page's
// public counts.

import type { Env } from '../types';
import { bad, json, readJson, TooLarge } from './http';
import { generateToken, tokenPrefix, hashToken, firstVerified } from './tokens';
import { bearer, permissionFor, adminMap } from './auth';
import { checkCreateRate, checkKeyDayRate } from './ratelimit';
import { deferLog } from './collect-log';
import { nanoid, collectIpHash, sha256Hex } from './reuse';
import * as db from './db';
import { validateNewCollection, validateCollectionEdit } from '../../src/schema/validate-collection';
import { CLIENT_ID } from '../../src/schema/validate-record';
import { mapUrl } from '../../src/map-path';
import { background, captchaRefusal, rejecter, type Defer } from './handler-kit';
import { cameFrom } from '../../../shared/came-from';

// ---- POST /collections -----------------------------------------------------

// Programmatic-abuse gate: verify an X-API-Key (prefix lookup + constant-time
// hash compare, not revoked). Returns the key's id + daily limit + stored hash.
async function verifyApiKey(env: Env, key: string): Promise<{ id: string; daily_limit: number; hash: string } | null> {
  const r = await firstVerified(key, await db.apiKeysByPrefix(env.DB, tokenPrefix(key)), (x) => x.key_hash);
  return r ? { id: r.id, daily_limit: r.daily_limit, hash: r.key_hash } : null;
}

// `client_key` (optional): a random key the create wizard sends once per run and
// again on a retry. A create whose reply was lost, sent again with the same key,
// gets the map it made (with three new links: the first ones were never seen,
// and only their hashes are kept) instead of a second map. Holding the key is
// the proof, as a queued point's client_id is; only its SHA-256 is stored.
export async function createCollection(env: Env, req: Request, defer?: Defer): Promise<Response> {
  const ipHash = await collectIpHash(req, env);
  const reject = rejecter(defer, env, { event: 'create', ip_hash: ipHash });
  const body = await readJson(req);
  if (body instanceof TooLarge) return bad(413, body.error);
  if (!body) return bad(400, 'invalid JSON body');
  if (body.client_key !== undefined && !(typeof body.client_key === 'string' && CLIENT_ID.test(body.client_key))) {
    return bad(400, 'client_key must be 16 to 64 letters, digits, - or _');
  }
  const clientKey = typeof body.client_key === 'string' ? await hashToken(body.client_key) : null;

  // Programmatic callers (MCP/REST) present an API key instead of Turnstile.
  const apiKey = req.headers.get('x-api-key');
  const k = apiKey ? await verifyApiKey(env, apiKey) : null;
  if (apiKey && !k) return reject(401, 'apiKey', 'invalid API key');
  if (!apiKey) {
    const noCaptcha = await captchaRefusal(env, req, body.turnstile_token, reject);
    if (noCaptcha) return noCaptcha;
  }
  const origin = new URL(req.url).origin;
  // A repeat (after the gate, before the rate limits: a retry spends no budget).
  const made = clientKey && (await db.collectionByClientKey(env.DB, clientKey));
  if (made) return repeatedCreate(env, defer, made, ipHash, origin);
  if (k ? !(await checkKeyDayRate(env.DB, k.hash, k.daily_limit)) : !(await checkCreateRate(env.DB, ipHash))) {
    return reject(429, 'rateLimit', k ? `API key daily limit (${k.daily_limit}) reached` : 'rate limit: 5 collections per day');
  }

  const v = validateNewCollection(body);
  if (!v.ok) return reject(400, 'schema', v.error, v.error);

  const moderation = body.moderation === 0 || body.moderation === false ? 0 : 1;
  const id = nanoid(10);
  const links = await newLinks(env, id);
  // The map and its three links in one transaction: a map is never left without them.
  try {
    await env.DB.batch([db.collectionInsert(env.DB, { id, ...v.value, moderation, ip_hash: ipHash, client_key_hash: clientKey, came_from: cameFrom(body.came_from) }), ...links.stmts]);
  } catch (e) {
    // Two repeats raced past the lookup; the unique index kept one map. Return it.
    const raced = clientKey && (await db.collectionByClientKey(env.DB, clientKey));
    if (raced) return repeatedCreate(env, defer, raced, ipHash, origin);
    throw e;
  }

  deferLog(defer, env.DB, { event: 'create', outcome: 'ok', collection_id: id, ip_hash: ipHash });
  return json(200, createdReply(origin, id, links.tokens));
}

type MapTokens = { admin: string; edit: string; view: string };

/** Three new links (admin, edit, view) for a map: the tokens, and their INSERTs unrun. */
async function newLinks(env: Env, collectionId: string): Promise<{ tokens: MapTokens; stmts: D1PreparedStatement[] }> {
  const tokens: MapTokens = { admin: generateToken('admin'), edit: generateToken('edit'), view: generateToken('view') };
  const stmts = await Promise.all((Object.entries(tokens) as Array<[keyof MapTokens, string]>).map(async ([permission, tok]) =>
    db.insertToken(env.DB, { collectionId, prefix: tokenPrefix(tok), hash: await hashToken(tok), permission }).stmt));
  return { tokens, stmts };
}

const createdReply = (origin: string, id: string, tokens: MapTokens) => ({
  id,
  links: {
    edit: mapUrl(origin, id, 'edit', tokens.edit),
    admin: mapUrl(origin, id, 'admin', tokens.admin),
    view: mapUrl(origin, id, 'view', tokens.view),
  },
  tokens, // shown once
});

/** A create sent again later than this is refused: a key that leaked cannot make admin links for ever. */
const REPLAY_WINDOW_MS = 24 * 60 * 60 * 1000;

/** The answer to a create sent again: the map it made, with new links. */
async function repeatedCreate(env: Env, defer: Defer | undefined, made: { id: string; created_at: string }, ipHash: string, origin: string): Promise<Response> {
  const { id } = made;
  if (!(Date.now() - Date.parse(made.created_at) <= REPLAY_WINDOW_MS)) {
    deferLog(defer, env.DB, { event: 'create', outcome: 'rejected', gate: 'client_key', collection_id: id, ip_hash: ipHash, detail: 'repeat after the window: no new links' });
    return bad(409, 'This map was first made more than a day ago. Open it with its own link, or start a new map.');
  }
  const links = await newLinks(env, id);
  await env.DB.batch(links.stmts);
  deferLog(defer, env.DB, { event: 'create', outcome: 'ok', collection_id: id, ip_hash: ipHash, detail: 'repeat: same client key, new links' });
  return json(200, createdReply(origin, id, links.tokens));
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
    // Send it back as base_rev when saving settings or the form.
    settings_rev: await settingsRev(c),
    counts,
  });
}

/** A version of the settings an owner edits (Edit map settings and Edit form
 *  both write them): changes with any of them, not with new points. */
export const settingsRev = (c: db.SettingsRow): Promise<string> =>
  sha256Hex(new TextEncoder().encode(JSON.stringify([c.name, c.purpose, c.description, c.data_year, c.license, c.schema_doc])).buffer as ArrayBuffer);

export const SETTINGS_CHANGED = 'The map settings changed since you opened them (saved on another tab or device). Reload to see them, then save again.';

/** Refusal for a save based on settings other than the current ones, or null
 *  to go on. `base_rev` is optional (the bharatlas MCP edit_map sends none). */
export async function staleSettings(c: db.SettingsRow, base: unknown): Promise<{ status: number; error: string } | null> {
  if (base === undefined) return null;
  if (typeof base !== 'string') return { status: 400, error: 'base_rev must be the settings_rev the settings were loaded with' };
  return base === (await settingsRev(c)) ? null : { status: 409, error: SETTINGS_CHANGED };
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

  const stale = await staleSettings(c, body.base_rev);
  if (stale) return bad(stale.status, stale.error);
  const counts = await db.statusCounts(env.DB, id);
  const cur = db.schemaOf(c);
  const v = validateCollectionEdit(body, { hasRecords: counts.total > 0, currentLicense: c.license, schema: cur });
  if (!v.ok) return bad(400, v.error);

  let schemaDoc: string | undefined;
  if (Object.keys(v.value.schema).length) {
    for (const [k, val] of Object.entries(v.value.schema)) { if (val === null) delete cur[k]; else cur[k] = val; }
    schemaDoc = JSON.stringify(cur);
  }
  // Written only over the settings read above (a save landing meanwhile wins, and this one is refused).
  if (!(await db.updateCollection(env.DB, id, c, v.value.col, schemaDoc))) return bad(409, SETTINGS_CHANGED);
  return json(200, { ok: true, settings_rev: await settingsRev({ ...c, ...v.value.col, schema_doc: schemaDoc ?? c.schema_doc } as db.SettingsRow) });
}
