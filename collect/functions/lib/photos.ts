// Photos on collect points. The phone resizes each photo (keeping only where and
// when it was taken) and uploads it before the point; the point then claims its
// photos by id. Only when a photo was taken is kept in its EXIF, whatever the
// client sent; where it was taken goes back into the file only when the client
// says its point was put there (meta.placed), as the point is public anyway. A photo is private (its map's admin, or the contributor of its
// point) until its point is approved, then public under the map's open licence.
// Deleting a point deletes its photos; photos never claimed are cleared after two
// weeks, and a map takes at most MAX_UNCLAIMED_PHOTOS_PER_DAY of them a day.
import type { Env } from '../types';
import { bad, json, readBytes, TooLarge } from './http';
import { bearer, linkFor, atLeast } from './auth';
import { hashToken, verifyToken } from './tokens';
import { nanoid, secretName, collectIpHash } from './reuse';
import { checkPhotoRate } from './ratelimit';
import { schemaOf } from './db';
import { isInIndia } from '../../src/geo/bounds';
import { readExif, writeExif } from '../../src/photos/exif';
import { PHOTO_ID, CLIENT_ID, type Field } from '../../src/schema/validate-record';
import { hiddenKeys } from '../../src/schema/hidden';
import { photoFields } from '../../src/schema/modes';
import { background, loggedWrite, type AttemptNote, type Defer } from './handler-kit';

export const MAX_PHOTO_BYTES = 2_000_000; // the phone sends ~300 KB; this is a safety cap
// A phone can be offline for days after uploading a point's photos (the point
// itself waiting for signal), so unclaimed photos are kept two weeks.
const ORPHAN_AGE_MS = 14 * 86_400_000;
// Photos not yet on a point, per map in the last 24 hours. A real day of
// collecting stays well under it; a script uploading photos it never attaches
// is stopped before it fills storage.
export const MAX_UNCLAIMED_PHOTOS_PER_DAY = 300;

/** Named at random, not by the photo's id (which the phone knows): the bucket is public, and only getPhoto
 *  decides who may see a photo. */
const r2Key = (collectionId: string) => `collect/${collectionId}/photos/${secretName()}.jpg`;
export const photoUrl = (origin: string, id: string) => `${origin}/api/collect/v1/photos/${id}`;

/** What the camera recorded, kept only when it makes sense. */
function cleanMeta(raw: string | null): { lat: number | null; lng: number | null; taken_at: string | null; source: string | null; placed: boolean } {
  let m: Record<string, unknown> = {};
  try { m = raw ? JSON.parse(raw) : {}; } catch { /* no metadata */ }
  const lat = typeof m.lat === 'number' ? m.lat : NaN;
  const lng = typeof m.lng === 'number' ? m.lng : NaN;
  const place = Number.isFinite(lat) && Number.isFinite(lng) && isInIndia(lng, lat);
  const t = typeof m.taken_at === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(m.taken_at) ? Date.parse(m.taken_at) : NaN;
  return {
    lat: place ? lat : null,
    lng: place ? lng : null,
    taken_at: Number.isFinite(t) && t <= Date.now() + 600_000 ? new Date(t).toISOString() : null,
    source: m.source === 'camera' || m.source === 'gallery' ? m.source : null,
    placed: place && m.placed === true,
  };
}

// ---- POST /collections/:id/photos (body: the JPEG) ----------------------------
// The row goes in before the file, so a Worker stopped between the two leaves a
// row with no file (unclaimed: the phone's retry fills it in, or the orphan
// purge clears it), never a file in R2 that nothing points at.

export function uploadPhoto(env: Env, req: Request, collectionId: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'upload_photo', collectionId,
    "Something went wrong on our side and the photo wasn't kept. Please try again.",
    (note) => storePhoto(env, req, collectionId, defer, note));
}

type PhotoRow = { id: string; r2_key: string };
const photoByClient = (env: Env, collectionId: string, clientKey: string): Promise<PhotoRow | null> =>
  env.DB.prepare('SELECT id, r2_key FROM collect_photos WHERE collection_id = ? AND client_key_hash = ?')
    .bind(collectionId, clientKey).first() as Promise<PhotoRow | null>;

async function storePhoto(env: Env, req: Request, collectionId: string, defer: Defer | undefined, note: AttemptNote): Promise<Response> {
  const via = await linkFor(env.DB, collectionId, bearer(req));
  if (!atLeast(via?.permission ?? null, 'edit')) return bad(401, 'unauthorised: needs the edit or admin link');
  const c = (await env.DB.prepare('SELECT status FROM collections WHERE id = ?').bind(collectionId).first()) as { status: string } | null;
  if (!c) return bad(404, 'not found');
  if (c.status === 'closed') return bad(403, 'this collection is closed to new records');

  const clientId = req.headers.get('x-client-id') ?? '';
  if (!CLIENT_ID.test(clientId)) return bad(400, 'x-client-id must be 16 to 64 letters, digits, - or _');
  const clientKey = await hashToken(clientId);
  const origin = new URL(req.url).origin;
  const answer = (id: string): Response => { note({ detail: `photo ${id}` }); return json(200, { id, url: photoUrl(origin, id) }); };
  // A repeat (the phone's retry): the same photo, unless its file never arrived
  // (the first try stopped after its row), when this one's bytes fill it in.
  const seen = await photoByClient(env, collectionId, clientKey);
  if (seen && (await env.R2.head(seen.r2_key))) return answer(seen.id);

  if (!seen) {
    const since = new Date(Date.now() - 86_400_000).toISOString();
    const unclaimed = (await env.DB.prepare('SELECT COUNT(*) AS n FROM collect_photos WHERE collection_id = ? AND record_id IS NULL AND created_at > ?')
      .bind(collectionId, since).first()) as { n: number } | null;
    if ((unclaimed?.n ?? 0) >= MAX_UNCLAIMED_PHOTOS_PER_DAY) {
      return bad(429, 'too many photos on this map are waiting for their points today; try again later');
    }
  }

  const sent = await readBytes(req, MAX_PHOTO_BYTES);
  if (sent instanceof TooLarge) return bad(413, 'photo too large');
  if (sent.byteLength < 4 || sent[0] !== 0xff || sent[1] !== 0xd8 || sent[2] !== 0xff) return bad(400, 'a photo must be a JPEG');
  // Only when it was taken is kept, as the phone does (prepare.ts): a photo from
  // any other client loses its camera details here too. Its place stays in the
  // private row; the file (public once approved) gets it only when the point
  // was put where the photo was taken.
  const meta = cleanMeta(req.headers.get('x-photo-meta'));
  const bytes = writeExif(sent, { takenAt: readExif(sent).takenAt, ...(meta.placed ? { lat: meta.lat!, lng: meta.lng! } : {}) });
  if (bytes.byteLength > MAX_PHOTO_BYTES) return bad(413, 'photo too large'); // what is stored, not just what was sent
  const put = (key: string) => env.R2.put(key, bytes, { httpMetadata: { contentType: 'image/jpeg' } });

  if (seen) {
    await put(seen.r2_key); // a failure throws: the row stays for the next retry
    return answer(seen.id);
  }

  const ipHash = await collectIpHash(req, env);
  if (!(await checkPhotoRate(env.DB, ipHash))) return bad(429, 'rate limit: too many photos this hour');

  const id = `ph_${nanoid(16)}`;
  const key = r2Key(collectionId);
  try {
    await env.DB.prepare(
      `INSERT INTO collect_photos (id, collection_id, record_id, r2_key, bytes, lat, lng, taken_at, source, client_key_hash, ip_hash, created_at)
       VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    ).bind(id, collectionId, key, bytes.byteLength, meta.lat, meta.lng, meta.taken_at, meta.source, clientKey, ipHash, new Date().toISOString()).run();
  } catch (e) {
    // Two repeats raced: the unique index kept the first. Return it.
    const raced = await photoByClient(env, collectionId, clientKey);
    if (raced) return answer(raced.id);
    throw e;
  }
  try {
    await put(key);
  } catch (e) {
    // No file: the row goes too (only while unclaimed, which it is: nobody has its id yet).
    await env.DB.prepare('DELETE FROM collect_photos WHERE id = ? AND record_id IS NULL').bind(id).run();
    throw e;
  }
  await background(defer, 'purgeOrphans', purgeOrphans(env, collectionId));
  return answer(id);
}

/** Photos uploaded but never claimed by a point (the point was abandoned). The
 *  rows go first, and only while still unclaimed (a point may claim one between
 *  the lookup and the delete); then their files. */
export async function purgeOrphans(env: Env, collectionId: string): Promise<void> {
  const cutoff = new Date(Date.now() - ORPHAN_AGE_MS).toISOString();
  const { results } = await env.DB.prepare(
    `DELETE FROM collect_photos WHERE id IN (
       SELECT id FROM collect_photos WHERE collection_id = ? AND record_id IS NULL AND created_at < ? LIMIT 50)
     AND record_id IS NULL RETURNING r2_key`,
  ).bind(collectionId, cutoff).run<PhotoFile>();
  if (results?.length) await env.R2.delete(results.map((r) => r.r2_key));
}

// ---- GET /photos/:id ------------------------------------------------------------

export async function getPhoto(env: Env, req: Request, id: string): Promise<Response> {
  if (!PHOTO_ID.test(id)) return bad(404, 'not found');
  const p = (await env.DB.prepare(
    `SELECT p.r2_key, p.collection_id, p.record_id, r.status, r.edit_token_hash, c.schema_doc
       FROM collect_photos p LEFT JOIN records r ON r.id = p.record_id JOIN collections c ON c.id = p.collection_id
      WHERE p.id = ?`,
  ).bind(id).first()) as { r2_key: string; collection_id: string; record_id: string | null; status: string | null; edit_token_hash: string | null; schema_doc: string } | null;
  if (!p) return bad(404, 'not found');

  const hidden = hiddenKeys(schemaOf(p).fields);
  const isPublic = p.status === 'published' && !(hidden.size && (await photoInHiddenField(env, p.record_id!, id, hidden)));
  if (!isPublic) {
    const token = bearer(req);
    const admin = atLeast((await linkFor(env.DB, p.collection_id, token))?.permission ?? null, 'admin');
    const owner = !!token && !!p.edit_token_hash && (await verifyToken(token, p.edit_token_hash));
    if (!admin && !owner) return bad(401, 'unauthorised');
  }
  const obj = await env.R2.get(p.r2_key);
  if (!obj) return bad(404, 'not found');
  return new Response(obj.body, {
    status: 200,
    headers: {
      'content-type': 'image/jpeg',
      'access-control-allow-origin': '*',
      // An hour, so a point rejected after approval stops showing its photo soon.
      'cache-control': isPublic ? 'public, max-age=3600' : 'private, no-store',
      'x-content-type-options': 'nosniff',
    },
  });
}

async function photoInHiddenField(env: Env, recordId: string, photoId: string, hidden: Set<string>): Promise<boolean> {
  const r = (await env.DB.prepare('SELECT properties FROM records WHERE id = ?').bind(recordId).first()) as { properties: string } | null;
  const props = r ? (JSON.parse(r.properties) as Record<string, unknown>) : {};
  return [...hidden].some((k) => Array.isArray(props[k]) && (props[k] as unknown[]).includes(photoId));
}

// ---- photos claimed by points ------------------------------------------------------

/** Every photo id a point's answers refer to. */
export function photoIdsIn(fields: Field[], props: Record<string, unknown>): string[] {
  return fields.filter((f) => f.type === 'photo').flatMap((f) => (Array.isArray(props[f.key]) ? (props[f.key] as string[]) : []));
}

/** Why these photos can't go on this point (another map's, or another point's), or null. */
export async function checkPhotos(env: Env, collectionId: string, ids: string[], recordId: string | null): Promise<string | null> {
  if (!ids.length) return null;
  if (new Set(ids).size !== ids.length) return 'the same photo is used twice';
  const { results } = await env.DB.prepare(
    `SELECT id, record_id FROM collect_photos WHERE collection_id = ? AND id IN (${ids.map(() => '?').join(',')})`,
  ).bind(collectionId, ...ids).all<{ id: string; record_id: string | null }>();
  if (results.length !== ids.length) return PHOTO_MISSING;
  if (results.some((r) => r.record_id && r.record_id !== recordId)) return 'a photo already belongs to another point';
  return null;
}

/** Claim these photos for a point (new ones, and ones it already has). False
 *  (and the new claims undone) when another point claimed one first. */
export async function claimPhotos(env: Env, recordId: string, ids: string[]): Promise<boolean> {
  if (!ids.length) return true;
  const { results } = await env.DB.prepare('SELECT id FROM collect_photos WHERE record_id = ?').bind(recordId).all<{ id: string }>();
  const had = new Set(results.map((r) => r.id));
  const claimed: string[] = [];
  for (const id of ids) {
    const r = await env.DB.prepare('UPDATE collect_photos SET record_id = ? WHERE id = ? AND (record_id IS NULL OR record_id = ?)').bind(recordId, id, recordId).run();
    if (!r.meta?.changes) {
      await releasePhotos(env, recordId, claimed);
      return false;
    }
    if (!had.has(id)) claimed.push(id);
  }
  return true;
}

/** Hand these photos back (unclaimed, cleared as orphans later) if this point holds them. */
export async function releasePhotos(env: Env, recordId: string, ids: string[]): Promise<void> {
  if (!ids.length) return;
  await env.DB.prepare('UPDATE collect_photos SET record_id = NULL WHERE record_id = ? AND id IN (SELECT value FROM json_each(?))')
    .bind(recordId, JSON.stringify(ids)).run();
}

/** A deleted photo row's file, from a DELETE ... RETURNING. */
export type PhotoFile = { r2_key: string };

/** The DELETE of a point's photo rows other than `keep` (all of them when
 *  empty), unrun, to go in one D1 batch with the point's own write; RETURNING
 *  their files for deletePhotoFiles. `onlyIf` makes it a no-op unless the
 *  point's write in the same batch took effect (the point now has this rev and
 *  these answers), so a refused edit never loses photos. */
export function photoRowsDelete(
  db: Pick<D1Database, 'prepare'>, recordId: string, keep: string[], onlyIf?: { rev: number; properties: string },
): D1PreparedStatement {
  const guard = onlyIf ? ' AND EXISTS (SELECT 1 FROM records WHERE id = ? AND rev = ? AND properties = ?)' : '';
  return db.prepare(`DELETE FROM collect_photos WHERE record_id = ? AND id NOT IN (SELECT value FROM json_each(?))${guard} RETURNING r2_key`)
    .bind(recordId, JSON.stringify(keep), ...(onlyIf ? [recordId, onlyIf.rev, onlyIf.properties] : []));
}

/** The files of photo rows already deleted, removed after the D1 change has
 *  committed: a failure only leaves files nothing points at (logged as
 *  "collect bg delete photo files failed"). */
export async function deletePhotoFiles(env: Env, defer: Defer | undefined, rows: PhotoFile[] | undefined): Promise<void> {
  if (rows?.length) await background(defer, 'delete photo files', env.R2.delete(rows.map((r) => r.r2_key)));
}

/** Said when a point names a photo the server doesn't have (the phone re-uploads it). */
export const PHOTO_MISSING = 'a photo was not uploaded to this map; take it again';

/** The point's photos as links, for lists, downloads and published data. */
export function photoLinks(fields: Field[], props: Record<string, unknown>, origin: string): Array<{ field: string; id: string; url: string }> {
  return photoFields(fields)
    .flatMap((f) => (Array.isArray(props[f.key]) ? (props[f.key] as string[]) : []).map((id) => ({ field: f.key, id, url: photoUrl(origin, id) })));
}

/** First photo of a point, for the model. */
export async function firstPhotoBytes(env: Env, recordId: string, firstId: string | undefined): Promise<Uint8Array | null> {
  if (!firstId) return null;
  const p = (await env.DB.prepare('SELECT r2_key FROM collect_photos WHERE id = ? AND record_id = ?').bind(firstId, recordId).first()) as { r2_key: string } | null;
  const obj = p ? await env.R2.get(p.r2_key) : null;
  return obj ? new Uint8Array(await obj.arrayBuffer()) : null;
}
