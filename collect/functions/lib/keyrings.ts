// Opt-in encrypted sync of a device's links.

import type { Env } from '../types';
import { bad, json, readJson, TooLarge } from './http';
import { hashToken, verifyToken } from './tokens';
import { bearer } from './auth';
import { checkKeyringRate } from './ratelimit';
import { collectIpHash } from './reuse';
import * as db from './db';
import { loggedWrite, WRITE_FAILED, type Defer } from './handler-kit';

// ---- /keyrings/:id — opt-in encrypted sync of a device's links --------------
// The blob is encrypted in the browser; the server stores ciphertext only, keyed
// by an id derived from the user's secret. The write key (also derived) is kept
// as a SHA-256 hash and gates update/delete. Concurrent writes are a 409 with the
// current blob so the client merges and retries. Unused for 12 months = deleted.

const KEYRING_ID = /^[0-9a-f]{32}$/;
const KEYRING_KEY = /^[A-Za-z0-9_-]{43}$/;
const B64URL = /^[A-Za-z0-9_-]+$/;
const KEYRING_MAX = 262_144;
const KEYRING_TTL_MS = 365 * 86_400_000;

function keyringKey(req: Request): string | null {
  const k = bearer(req);
  return k && KEYRING_KEY.test(k) ? k : null;
}

export async function getKeyring(env: Env, _req: Request, id: string): Promise<Response> {
  if (!KEYRING_ID.test(id)) return bad(400, 'bad keyring id');
  const row = await db.getKeyring(env.DB, id);
  if (!row) return bad(404, 'not found');
  await db.touchKeyring(env.DB, id); // a read is use: keeps it past the 12-month purge
  return json(200, { blob: row.blob, updated_at: row.updated_at });
}

// Writes are logged with no map and only the first characters of the id (it is
// derived from the person's sync secret): enough to follow one keyring's writes.
const shortId = (id: string): string => (KEYRING_ID.test(id) ? `keyring ${id.slice(0, 8)}` : 'bad keyring id');

export function putKeyring(env: Env, req: Request, id: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'keyring_put', null, WRITE_FAILED, (note) => { note({ detail: shortId(id) }); return put(env, req, id); });
}

async function put(env: Env, req: Request, id: string): Promise<Response> {
  if (!KEYRING_ID.test(id)) return bad(400, 'bad keyring id');
  const key = keyringKey(req);
  if (!key) return bad(401, 'unauthorised');
  if (!(await checkKeyringRate(env.DB, await collectIpHash(req, env)))) return bad(429, 'rate limit: too many sync writes');
  const body = await readJson(req);
  if (body instanceof TooLarge) return bad(413, body.error);
  const blob = body?.blob;
  if (typeof blob !== 'string' || !blob) return bad(400, 'blob required');
  if (blob.length > KEYRING_MAX) return bad(413, 'keyring too large');
  if (!B64URL.test(blob)) return bad(400, 'blob must be base64url');
  const base = typeof body?.base === 'string' ? body.base : null;

  await db.purgeStaleKeyrings(env.DB, new Date(Date.now() - KEYRING_TTL_MS).toISOString());
  const row = await db.getKeyring(env.DB, id);
  if (!row) {
    // Writing against a version that no longer exists = sync was turned off
    // (or the keyring expired) elsewhere: tell the device to stop, don't revive it.
    if (base) return bad(410, 'this synced copy was deleted');
    try {
      return json(200, { updated_at: await db.insertKeyring(env.DB, { id, write_hash: await hashToken(key), blob }) });
    } catch (e) {
      // Another device created it a moment ago: a conflict to merge, as for any stale write.
      const now = await db.getKeyring(env.DB, id);
      if (!now) throw e;
      return json(409, { blob: now.blob, updated_at: now.updated_at });
    }
  }
  if (!(await verifyToken(key, row.write_hash))) return bad(401, 'unauthorised');
  const updated = base ? await db.updateKeyring(env.DB, id, blob, base) : null;
  if (!updated) return json(409, { blob: row.blob, updated_at: row.updated_at });
  return json(200, { updated_at: updated });
}

export function deleteKeyring(env: Env, req: Request, id: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'keyring_delete', null, WRITE_FAILED, async (note) => {
    note({ detail: shortId(id) });
    if (!KEYRING_ID.test(id)) return bad(400, 'bad keyring id');
    const key = keyringKey(req);
    const row = key ? await db.getKeyring(env.DB, id) : null;
    if (!key || (row && !(await verifyToken(key, row.write_hash)))) return bad(401, 'unauthorised');
    if (row) await db.deleteKeyring(env.DB, id);
    return json(200, { deleted: true });
  });
}
