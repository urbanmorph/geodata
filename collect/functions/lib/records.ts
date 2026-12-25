// Points: list, add, moderate, and the record owner's own get / edit / delete /
// de-identify (rec_ token or admin). A record's admin_ctx is filled out of band
// after it is saved (enrich, below).

import type { Env } from '../types';
import { bad, json, readJson, TooLarge } from './http';
import { generateRecordToken, hashToken, verifyToken } from './tokens';
import { bearer, permissionFor, linkFor, atLeast, isAdmin, adminMap } from './auth';
import { checkRecordRate, recordRateKey } from './ratelimit';
import { deferLog } from './collect-log';
import { nanoid, collectIpHash } from './reuse';
import * as db from './db';
import { recordStatusFor } from './moderation';
import { validateRecordProperties, CLIENT_ID, type Field } from '../../src/schema/validate-record';
import { hiddenFields, visibleFields, keepHidden, withoutHidden } from '../../src/schema/hidden';
import { checkGeometry, geometryAllowed } from '../../src/geo/bounds';
import { distillAdminCtx, representativeCoord } from '../../src/geo/admin-ctx';
import { modeOf, usesAi } from '../../src/schema/modes';
import { photoIdsIn, checkPhotos, claimPhotos, releasePhotos, photoRowsDelete, deletePhotoFiles, photoLinks, type PhotoFile } from './photos';
import { runAi, drainAi, publicNotes } from './ai';
import { background, captchaRefusal, contributorOf, CONTRIBUTOR_TOO_LONG, rejecter, loggedWrite, WRITE_FAILED, type AttemptNote, type Defer } from './handler-kit';

const BHARATLAS_ORIGIN = 'https://bharatlas.com';

// Locate enrichment (Phase 4). Best-effort: ask bharatlas /api/v1/locate for the
// admin context at a record's representative vertex. Any error (network, timeout,
// bad shape) resolves to null. Callers run this OFF the write path (via
// waitUntil) so a slow locate never delays the contributor's "Add".
async function enrich(env: Env, geometry: unknown): Promise<string | null> {
  const c = representativeCoord(geometry);
  if (!c) return null;
  const origin = env.LOCATE_ORIGIN || BHARATLAS_ORIGIN;
  try {
    const res = await fetch(`${origin}/api/v1/locate?lat=${c[1]}&lng=${c[0]}`, {
      signal: AbortSignal.timeout(4000),
    });
    if (!res.ok) return null;
    const data = (await res.json()) as { results?: unknown };
    const ctx = distillAdminCtx(data?.results);
    return ctx ? JSON.stringify(ctx) : null;
  } catch {
    return null;
  }
}

// Enrich a stored record's admin_ctx out of band. Written only on a successful
// locate, and only while the point is still where it was looked up (a slow
// lookup of an earlier place must not land on a point moved since).
async function enrichRecord(env: Env, recordId: string, geometry: unknown): Promise<void> {
  const ctx = await enrich(env, geometry);
  if (ctx) await env.DB.prepare('UPDATE records SET admin_ctx = ? WHERE id = ? AND geometry = ?').bind(ctx, recordId, JSON.stringify(geometry)).run();
}
// ---- GET /collections/:id/records ------------------------------------------

export async function listRecords(env: Env, req: Request, id: string, defer?: Defer): Promise<Response> {
  const perm = await permissionFor(env.DB, id, bearer(req));
  if (!perm) return bad(401, 'unauthorised');

  const url = new URL(req.url);
  const wanted = url.searchParams.get('status') || '';
  // Read scope: only admin may see pending/rejected; others get published only.
  let status: string | undefined = 'published';
  if (atLeast(perm, 'admin')) status = wanted || undefined;
  else if (wanted && wanted !== 'published') return bad(403, 'only admin can read un-moderated records');

  const limit = Math.min(Math.max(parseInt(url.searchParams.get('limit') || '500', 10) || 500, 1), 2000);
  const offset = Math.max(parseInt(url.searchParams.get('offset') || '0', 10) || 0, 0);
  const afterParam = url.searchParams.get('after');
  const after = afterParam === null ? undefined : parseCursor(afterParam);
  if (after === null) return bad(400, 'after must be the next value from the previous page');
  // fields=geometry: just the shapes (the capture and view maps draw them), no answers.
  const geometryOnly = url.searchParams.get('fields') === 'geometry';
  const rows = await db.listRecords(env.DB, id, { status, limit, offset, after, geometryOnly });
  const next = (): string | null => (rows.length === limit ? `${rows[rows.length - 1].created_at}~${rows[rows.length - 1].id}` : null);
  if (geometryOnly) {
    return json(200, { type: 'FeatureCollection', features: rows.map((r) => ({ type: 'Feature', id: r.id, geometry: JSON.parse(r.geometry), properties: {} })), next: next() });
  }
  // Admin only: which link added each record (id + the admin's label for it).
  const isAdmin = atLeast(perm, 'admin');
  const labels = isAdmin ? await db.linkLabels(env.DB, id) : null;
  const c = await db.getCollection(env.DB, id);
  const schema: { fields: Field[]; mode?: string } = c ? db.schemaOf(c) : { fields: [] };
  // The owner looking at the map is a good moment to catch up on notes still to
  // come: once per look (the first page), not once per page.
  const firstPage = !after && offset === 0;
  if (firstPage && isAdmin && usesAi(modeOf(schema)) && defer) await background(defer, 'drainAi', drainAi(env, id));

  const features = rows.map((r) => featureOf(r, schema.fields, { labels, origin: url.origin }));
  // `next`: pass it back as `after` for the following page (null = that was the last).
  return json(200, { type: 'FeatureCollection', features, next: next() });
}

/** One record as the list shows it. `labels` (the map's link labels) is given
 *  only to the owner, who also sees hidden fields and the model's notes as they
 *  are; shared links see neither. `_rev` is the content version an approve sends back. */
function featureOf(r: db.RecordRow, fields: Field[], { labels, origin }: { labels: Map<string, string | null> | null; origin: string }) {
  const isAdmin = !!labels;
  const all = JSON.parse(r.properties) as Record<string, unknown>;
  // Hidden fields stay in the data for the owner, not for shared links.
  const props = isAdmin ? all : withoutHidden(all, fields);
  return {
    type: 'Feature' as const,
    id: r.id,
    geometry: JSON.parse(r.geometry),
    properties: {
      ...props,
      _photos: photoLinks(fields, props, origin),
      _ai: isAdmin ? (r.ai ? JSON.parse(r.ai) : null) : publicNotes(r.ai),
      _status: r.status,
      _rev: r.rev,
      _contributor: r.contributor,
      _created_at: r.created_at,
      _captured_at: r.captured_at ?? null,
      _admin_ctx: r.admin_ctx ? JSON.parse(r.admin_ctx) : null,
      _source: r.source,
      ...(labels ? { _link_id: r.token_id ?? null, _link_label: (r.token_id && labels.get(r.token_id)) || null } : {}),
    },
  };
}

export const CHANGED_SINCE_OPENED = 'This point changed since you opened it. Reload to see the new version.';

/** The 409 for an owner's write on a point that changed since they saw it,
 *  carrying the point as it is now (in the list's shape) so the review screen
 *  can show it without fetching the whole map again; 404 when it is gone. */
export async function changedSinceOpened(env: Env, req: Request, recordId: string): Promise<Response> {
  const now = await db.getRecord(env.DB, recordId);
  if (!now) return bad(404, 'not found');
  const c = await db.getCollection(env.DB, now.collection_id);
  const record = featureOf(now, c ? db.schemaOf(c).fields : [], { labels: await db.linkLabels(env.DB, now.collection_id), origin: new URL(req.url).origin });
  return json(409, { error: CHANGED_SINCE_OPENED, record });
}

/** The `rev` a write was based on: undefined when not sent (older callers such
 *  as the bharatlas MCP), null when it is not a whole number 0 or more. */
export function revOf(v: unknown): number | undefined | null {
  if (v === undefined) return undefined;
  return Number.isInteger(v) && (v as number) >= 0 ? (v as number) : null;
}

/** A page cursor (`created_at~id`), or null when it isn't one. */
function parseCursor(v: string): db.RecordCursor | null {
  const m = /^(\d{4}-[^~]{1,40})~([A-Za-z0-9_-]{1,64})$/.exec(v);
  return m ? { created_at: m[1], id: m[2] } : null;
}

const REASON_MAX = 500;
export async function addRecord(env: Env, req: Request, id: string, defer?: Defer): Promise<Response> {
  const ipHash = await collectIpHash(req, env);
  const reject = rejecter(defer, env, { event: 'contribute', collection_id: id, ip_hash: ipHash });
  const via = await linkFor(env.DB, id, bearer(req));
  const perm = via?.permission ?? null;
  if (!atLeast(perm, 'edit')) return bad(401, 'unauthorised: needs the edit or admin link');

  const c = await db.getCollection(env.DB, id);
  if (!c) return bad(404, 'not found');
  if (c.status === 'closed') return bad(403, 'this collection is closed to new records');

  const body = await readJson(req);
  if (body instanceof TooLarge) return bad(413, body.error);
  if (!body) return bad(400, 'invalid JSON body');
  if (body.client_id !== undefined && !(typeof body.client_id === 'string' && CLIENT_ID.test(body.client_id))) {
    return bad(400, 'client_id must be 16 to 64 letters, digits, - or _');
  }
  const clientKey = typeof body.client_id === 'string' ? await hashToken(body.client_id) : null;
  const contributor = contributorOf(body.contributor);
  if (contributor === undefined) return bad(400, CONTRIBUTOR_TOO_LONG);

  const noCaptcha = await captchaRefusal(env, req, body.turnstile_token, reject);
  if (noCaptcha) return noCaptcha;
  // A repeat of a queued point that already saved: before the rate limit, so a
  // retry never spends the contributor's hourly budget.
  const seen = clientKey && (await db.recordByClientKey(env.DB, id, clientKey));
  if (seen) return resendRecord(env, c, seen);
  if (!(await checkRecordRate(env.DB, recordRateKey(via!.id, ipHash)))) return reject(429, 'rateLimit', 'rate limit: 200 records per hour');

  const geometry = body.geometry;
  const shape = checkGeometry(geometry);
  if (!shape.ok) return reject(400, 'bounds', shape.error, shape.error);

  const schema = db.schemaOf(c);
  if (!geometryAllowed(geometry, schema.geometry)) return bad(400, `this collection accepts ${schema.geometry.join(', ')} geometry`);

  const mode = modeOf(schema);
  const validated = validateRecordProperties(schema.fields, body.properties, { photosOnly: mode === 'photos_ai' });
  if (!validated.ok) return reject(400, 'schema', validated.error, validated.error);
  const photoIds = photoIdsIn(schema.fields, validated.properties);
  const photoProblem = await checkPhotos(env, id, photoIds, null);
  if (photoProblem) return reject(400, 'photos', photoProblem, photoProblem);

  // The owner's own captures publish immediately; only contributor input is
  // moderated. A point the model fills in always waits for a person's check.
  const status = mode === 'photos_ai' ? 'pending' : recordStatusFor(atLeast(perm, 'admin'), c.moderation);
  const wantsNotes = usesAi(mode) && photoIds.length > 0;
  const recId = nanoid(10);
  const recToken = generateRecordToken();

  try {
    await db.insertRecord(env.DB, {
      id: recId,
      collectionId: id,
      status,
      geometry: JSON.stringify(geometry),
      properties: JSON.stringify(validated.properties),
      admin_ctx: null, // filled out of band below (never blocks the write)
      contributor,
      edit_token_hash: await hashToken(recToken),
      ip_hash: ipHash,
      token_id: via!.id,
      client_key_hash: clientKey,
      captured_at: plausibleCaptureTime(body.captured_at),
      ai: wantsNotes ? JSON.stringify({ status: 'queued' }) : null,
    });
  } catch (e) {
    // Two repeats raced past the lookup; the unique index kept one. Return it.
    const raced = clientKey && (await db.recordByClientKey(env.DB, id, clientKey));
    if (raced) return resendRecord(env, c, raced);
    throw e;
  }
  // Claimed after the insert: if another point took a photo first, this one goes.
  if (!(await claimPhotos(env, recId, photoIds))) {
    await db.deleteRecord(env.DB, recId);
    return bad(400, 'a photo already belongs to another point');
  }
  await db.touchCollection(env.DB, id);

  await Promise.all([
    background(defer, 'enrich', enrichRecord(env, recId, geometry)),
    wantsNotes ? background(defer, 'runAi', runAi(env, recId)) : null,
  ]);

  deferLog(defer, env.DB, { event: 'contribute', outcome: 'ok', collection_id: id, ip_hash: ipHash });
  return json(200, { id: recId, status, rev: 0, edit_token: recToken });
}

// The phone's capture time, kept when plausible: an ISO time, not more than a
// few minutes ahead (clock skew) and under a year old. Anything else is ignored
// and the server's own time (created_at) stands.
const CAPTURE_SKEW_MS = 10 * 60_000;
const CAPTURE_MAX_AGE_MS = 365 * 86400_000;
export function plausibleCaptureTime(v: unknown, nowMs = Date.now()): string | null {
  if (typeof v !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(v)) return null;
  const t = Date.parse(v);
  if (!Number.isFinite(t) || t > nowMs + CAPTURE_SKEW_MS || t < nowMs - CAPTURE_MAX_AGE_MS) return null;
  return new Date(t).toISOString(); // one format for every stored time
}

// A queued point sent again (offline capture queue). Only the hash of its first
// edit token is stored, so the phone gets a new one; the old one stops working.
// Holding the client_id is the proof: it never leaves the phone that made the point.
// The first save may have stopped between the insert and claiming its photos, so
// they are claimed again (a no-op when they already are), or they'd be cleared
// as abandoned two weeks later.
async function resendRecord(env: Env, c: db.CollectionRow, rec: { id: string; status: string; properties: string; rev: number }): Promise<Response> {
  await claimPhotos(env, rec.id, photoIdsIn(db.schemaOf(c).fields, JSON.parse(rec.properties)));
  const token = generateRecordToken();
  await db.setRecordTokenHash(env.DB, rec.id, await hashToken(token));
  return json(200, { id: rec.id, status: rec.status, rev: rec.rev, edit_token: token });
}

// ---- POST /records/:id/moderate --------------------------------------------

export function moderateRecord(env: Env, req: Request, recordId: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'moderate', null, WRITE_FAILED, (note) => moderateOne(env, req, recordId, note));
}

async function moderateOne(env: Env, req: Request, recordId: string, note: AttemptNote): Promise<Response> {
  note({ detail: `record ${recordId}` });
  const rec = await db.getRecord(env.DB, recordId);
  if (!rec) return bad(404, 'not found');
  note({ collection_id: rec.collection_id });
  if (!(await isAdmin(env, req, rec.collection_id))) return bad(401, 'unauthorised');

  const body = await readJson(req);
  if (body instanceof TooLarge) return bad(413, body.error);
  const status = body?.status;
  if (status !== 'published' && status !== 'rejected' && status !== 'pending') {
    return bad(400, 'status must be published, rejected, or pending');
  }
  const reason = typeof body?.reason === 'string' ? body.reason : null;
  if (reason && reason.length > REASON_MAX) return bad(400, `reason must be at most ${REASON_MAX} characters`);
  // The version the owner looked at: a point edited since is not moderated unseen.
  const rev = revOf(body?.rev);
  if (rev === null) return bad(400, 'rev must be a whole number (the _rev the point was shown with)');
  if (rev !== undefined && rev !== rec.rev) return changedSinceOpened(env, req, recordId);
  if (status === 'published') {
    // "Just photos" points are saved without their other answers: those must be
    // filled (from the model's notes, or by hand) before the point is approved,
    // whatever the map's mode is now (it may have changed since).
    const c = await db.getCollection(env.DB, rec.collection_id);
    const v = validateRecordProperties(c ? db.schemaOf(c).fields : [], JSON.parse(rec.properties));
    if (!v.ok) return bad(400, `${v.error} before approving`);
  }
  // Written only while the point is as checked above (an edit may land meanwhile).
  if (!(await db.setRecordStatus(env.DB, recordId, rec.rev, status, reason))) return changedSinceOpened(env, req, recordId);
  return json(200, { id: recordId, status, rev: rec.rev });
}

// ---- POST /collections/:id/moderate-all ------------------------------------
// Bulk moderation: move every record in one status to another in a single call
// (the "Approve all N" action). Defaults to pending → published. Admin only.
// `seen` (optional, at most SEEN_MAX): the [{id, rev}] the owner was shown; then
// only those points move, and only while unchanged since. The app sends its
// list in batches of SEEN_MAX. Without it (bharatlas MCP) every point in `from`
// moves, as before.
export const SEEN_MAX = 500;
const RECORD_ID = /^[A-Za-z0-9_-]{1,64}$/;

export function moderateAll(env: Env, req: Request, id: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'moderate_all', id, WRITE_FAILED, (note) => moderateMany(env, req, id, note));
}

async function moderateMany(env: Env, req: Request, id: string, note: AttemptNote): Promise<Response> {
  const c = await adminMap(env, req, id);
  if (c instanceof Response) return c;
  const body = await readJson(req);
  if (body instanceof TooLarge) return bad(413, body.error);
  const from = body?.from === 'rejected' ? 'rejected' : 'pending';
  const to = body?.to === 'rejected' ? 'rejected' : 'published';
  const seen = seenList(body?.seen);
  if (seen === null) return bad(400, `seen must be a list of at most ${SEEN_MAX} {id, rev} the points were shown with`);
  const moved = (changed: number, skipped: number, stale: number): Response => {
    note({ detail: `${from} to ${to}: changed ${changed}, skipped ${skipped}, stale ${stale}` });
    return json(200, { from, to, changed, skipped, stale });
  };
  if (!seen && to === 'rejected') return moved(await db.setAllRecordStatus(env.DB, id, from, to), 0, 0); // rejecting needs no answers
  const shown = seen && new Map(seen.map((s) => [s.id, s.rev]));
  const rows = shown ? await db.recordAnswersOf(env.DB, id, from, [...shown.keys()]) : await db.recordAnswers(env.DB, id, from);
  // Points edited since the owner saw them are left for another look.
  const current = rows.filter((r) => !shown || shown.get(r.id) === r.rev);
  // Approve only points whose answers are all filled in ("just photos" points
  // wait for theirs; the map may have been switched out of that mode since).
  const schema = db.schemaOf(c);
  const ready = to === 'published' ? current.filter((r) => validateRecordProperties(schema.fields, r.properties).ok) : current;
  // One transaction: every ready point moves, or none does (one UPDATE per point
  // used to run past D1's query limit and stop part-way). Each moves only at the
  // rev read here, so an edit landing meanwhile keeps its point back too.
  const results = ready.length ? await env.DB.batch(db.setStatusOfIds(env.DB, id, ready, from, to)) : [];
  const changed = results.reduce((n, r) => n + ((r.meta?.changes as number) ?? 0), 0);
  return moved(changed, current.length - ready.length, rows.length - current.length + (ready.length - changed));
}

/** The `seen` list: undefined when not sent, null when malformed or too long. */
function seenList(v: unknown): db.SeenRev[] | undefined | null {
  if (v === undefined) return undefined;
  if (!Array.isArray(v) || v.length > SEEN_MAX) return null;
  const out: db.SeenRev[] = [];
  for (const s of v) {
    const rev = revOf((s as db.SeenRev | null)?.rev);
    if (!s || typeof s.id !== 'string' || !RECORD_ID.test(s.id) || typeof rev !== 'number') return null;
    out.push({ id: s.id, rev });
  }
  return out;
}

// ---- record-owner ops (rec_ token or admin): get / edit / delete / de-identify

async function recordAuth(
  env: Env,
  req: Request,
  recordId: string,
): Promise<{ record: db.RecordRow; isAdmin: boolean } | null> {
  const record = await db.getRecord(env.DB, recordId);
  if (!record) return null;
  const token = bearer(req);
  if (!token) return null;
  const perm = await permissionFor(env.DB, record.collection_id, token);
  if (atLeast(perm, 'admin')) return { record, isAdmin: true };
  if (record.edit_token_hash && (await verifyToken(token, record.edit_token_hash))) {
    return { record, isAdmin: false };
  }
  return null;
}

export async function getRecordForEdit(env: Env, req: Request, recordId: string): Promise<Response> {
  const auth = await recordAuth(env, req, recordId);
  if (!auth) return bad(401, 'unauthorised');
  const c = await db.getCollection(env.DB, auth.record.collection_id);
  if (!c) return bad(404, 'not found');
  const r = auth.record;
  const props = JSON.parse(r.properties) as Record<string, unknown>;
  const schema = db.schemaOf(c);
  return json(200, {
    id: r.id,
    status: r.status,
    rev: r.rev,
    contributor: r.contributor,
    geometry: JSON.parse(r.geometry),
    properties: props,
    photos: photoLinks(schema.fields, props, new URL(req.url).origin),
    schema,
    collection_name: c.name,
  });
}

export function editRecord(env: Env, req: Request, recordId: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'edit_record', null, WRITE_FAILED, (note) => editOne(env, req, recordId, defer, note));
}

async function editOne(env: Env, req: Request, recordId: string, defer: Defer | undefined, note: AttemptNote): Promise<Response> {
  note({ detail: `record ${recordId}` });
  const auth = await recordAuth(env, req, recordId);
  if (!auth) return bad(401, 'unauthorised');
  note({ collection_id: auth.record.collection_id, detail: `record ${recordId}, by ${auth.isAdmin ? 'admin' : 'contributor'}` });
  const c = await db.getCollection(env.DB, auth.record.collection_id);
  if (!c) return bad(404, 'not found');
  const body = await readJson(req);
  if (body instanceof TooLarge) return bad(413, body.error);
  if (!body) return bad(400, 'invalid JSON body');

  const schema = db.schemaOf(c);
  const patch: db.RecordPatch = {};
  let movedGeometry: unknown;
  let photoIds: string[] | undefined;

  if (body.geometry !== undefined) {
    const shape = checkGeometry(body.geometry);
    if (!shape.ok) return bad(400, shape.error);
    if (!geometryAllowed(body.geometry, schema.geometry)) return bad(400, `this collection accepts ${schema.geometry.join(', ')} geometry`);
    patch.geometry = JSON.stringify(body.geometry);
    if (patch.geometry !== auth.record.geometry) {
      movedGeometry = body.geometry;
      patch.admin_ctx = null; // the old place's state and district: looked up again below
    }
  }
  if (body.properties !== undefined) {
    // Only a "just photos" point still waiting for its check may leave answers blank.
    const v = validateRecordProperties(schema.fields, body.properties, { photosOnly: modeOf(schema) === 'photos_ai' && auth.record.status !== 'published' });
    if (!v.ok) return bad(400, v.error);
    photoIds = photoIdsIn(schema.fields, v.properties);
    const problem = await checkPhotos(env, c.id, photoIds, recordId);
    if (problem) return bad(400, problem);
    // Hidden fields aren't on the form any more, so an edit never sends them:
    // keep their saved values (hiding a field must never lose its data).
    const saved = JSON.parse(auth.record.properties) as Record<string, unknown>;
    patch.properties = JSON.stringify(keepHidden(saved, v.properties, schema.fields));
    // The notes are about the first photo: another one (or none) starts them again.
    if (photoIds[0] !== photoIdsIn(visibleFields(schema.fields), saved)[0]) {
      patch.ai = photoIds.length && usesAi(modeOf(schema)) ? JSON.stringify({ status: 'queued' }) : null;
    }
  }
  // R3: a contributor edit goes back to pending for re-review (when moderated).
  if (!auth.isAdmin && (c.moderation || modeOf(schema) === 'photos_ai')) patch.status = 'pending';
  const base = auth.record.rev;
  const update = db.recordUpdate(env.DB, recordId, patch, base);
  if (!update) return json(200, { id: recordId, status: auth.record.status, rev: base });
  const rev = patch.geometry !== undefined || patch.properties !== undefined ? base + 1 : base;

  // Photos in hidden fields stay with the point, like the rest of their data.
  const keep = photoIds && [...photoIds, ...photoIdsIn(hiddenFields(schema.fields), JSON.parse(patch.properties!))];
  if (keep && !(await claimPhotos(env, recordId, keep))) return bad(400, 'a photo already belongs to another point');
  // The point and its dropped photo rows in one transaction, written only over
  // the version read above (merged into); the dropped files go after it commits.
  const [written, dropped] = await env.DB.batch([
    update,
    ...(keep ? [photoRowsDelete(env.DB, recordId, keep, { rev, properties: patch.properties! })] : []),
  ]);
  if (!written.meta?.changes) {
    // Edited (or deleted) meanwhile: photos claimed for this edit go back, unless the point now uses them.
    const now = await db.getRecord(env.DB, recordId);
    if (keep) await releasePhotos(env, recordId, keep.filter((p) => !(now && photoIdsIn(schema.fields, JSON.parse(now.properties)).includes(p))));
    return now ? bad(409, CHANGED_SINCE_OPENED) : bad(404, 'not found');
  }
  await deletePhotoFiles(env, defer, dropped?.results as PhotoFile[] | undefined);

  await Promise.all([
    movedGeometry !== undefined ? background(defer, 'enrich', enrichRecord(env, recordId, movedGeometry)) : null,
    patch.ai ? background(defer, 'runAi', runAi(env, recordId)) : null,
  ]);
  return json(200, { id: recordId, status: patch.status ?? auth.record.status, rev });
}

// A point and its photo rows go in one transaction, then its photo files (a
// failure there only leaves files nothing points at). A point already deleted
// (a repeat of a delete whose reply was lost) says so instead of "unauthorised".
export function deleteRecordHandler(env: Env, req: Request, recordId: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'delete_record', null, WRITE_FAILED, async (note) => {
    note({ detail: `record ${recordId}` });
    const auth = await recordAuth(env, req, recordId);
    if (!auth) return (await db.getRecord(env.DB, recordId)) ? bad(401, 'unauthorised') : bad(404, 'already deleted');
    note({ collection_id: auth.record.collection_id, detail: `record ${recordId}, by ${auth.isAdmin ? 'admin' : 'contributor'}` });
    return deleteOne(env, recordId, defer);
  });
}

async function deleteOne(env: Env, recordId: string, defer: Defer | undefined): Promise<Response> {
  const [photos, gone] = await env.DB.batch([photoRowsDelete(env.DB, recordId, []), db.recordDelete(env.DB, recordId)]);
  if (!gone.meta?.changes) return bad(404, 'already deleted');
  await deletePhotoFiles(env, defer, photos.results as PhotoFile[] | undefined);
  return json(200, { id: recordId, deleted: true });
}

export function deidentifyRecordHandler(env: Env, req: Request, recordId: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'deidentify', null, WRITE_FAILED, async (note) => {
    note({ detail: `record ${recordId}` });
    const auth = await recordAuth(env, req, recordId);
    if (!auth) return bad(401, 'unauthorised');
    note({ collection_id: auth.record.collection_id });
    await db.deidentifyRecord(env.DB, recordId);
    return json(200, { id: recordId, contributor: null });
  });
}
