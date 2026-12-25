// Bulk import of an owner's points.

import type { Env } from '../types';
import { json, readJson, TooLarge, MAX_IMPORT_BYTES } from './http';
import { generateRecordToken, hashToken } from './tokens';
import { adminMap } from './auth';
import { nanoid, collectIpHash } from './reuse';
import * as db from './db';
import { recordStatusFor } from './moderation';
import { validateRecordProperties } from '../../src/schema/validate-record';
import { hiddenFields, keepHidden, withoutHidden } from '../../src/schema/hidden';
import { checkGeometry, geometryAllowed } from '../../src/geo/bounds';
import { contributorOf, CONTRIBUTOR_TOO_LONG, reasonList, withAttempt, type Attempt, type Defer } from './handler-kit';

// ---- POST /collections/:id/import ------------------------------------------
// Bulk import (admin only) — Phase 5. Server re-validates every record (never
// trusts the client); admin-authed so it skips the per-contributor rate limit.
// A throwaway edit-token hash means imported records have no contributor owner
// (admin manages them). Enrichment is skipped in bulk (admin_ctx stays null).
// A row may carry `client_id`, the importer's own id for it (scoped to the map):
// re-importing it updates that record in place instead of adding a copy, so a
// re-run adds nothing and a corrected re-run fixes the rows it changed. Rows
// without client_id are added every time, as before.

export async function importRecords(env: Env, req: Request, id: string, defer?: Defer): Promise<Response> {
  const started = Date.now();
  const ipHash = await collectIpHash(req, env);
  return withAttempt(defer, env, 'import', id, { started, ip_hash: ipHash },
    'Something went wrong on our side and nothing was imported. Please try again.',
    (a) => importInto(env, req, id, ipHash, a));
}

// Rows per D1 batch (one transaction and one round trip each): 5000 rows are 20
// round trips, and the app's 500-row requests 2, so a request stays well inside
// the edge's time limit even when each write takes seconds.
const IMPORT_BATCH = 250;
const IMPORT_CLIENT_ID_MAX = 128;
const CONTROL_CHARS = /[\u0000-\u001f\u007f]/;

async function importInto(env: Env, req: Request, id: string, ipHash: string, { attemptId, log, refuse }: Attempt): Promise<Response> {
  const c = await adminMap(env, req, id, refuse);
  if (c instanceof Response) return c;
  if (c.status === 'closed') return refuse(403, 'closed', 'this collection is closed');

  const body = await readJson(req, MAX_IMPORT_BYTES);
  if (body instanceof TooLarge) return refuse(413, 'body', body.error);
  if (!body) return refuse(400, 'body', 'invalid JSON body');
  const recs = body.records;
  if (!Array.isArray(recs)) return refuse(400, 'body', 'records must be an array');
  if (recs.length > 5000) return refuse(413, 'body', 'import at most 5000 records per request');

  // Rights gate (Phase 5): the importer must attest the right to publish this
  // data under the map's open licence, and name the source (per-record provenance).
  if (body.rights_confirmed !== true) return refuse(400, 'rights', 'confirm you have the right to publish this data under the map licence');
  const source = typeof body.source === 'string' ? body.source.trim() : '';
  if (!source) return refuse(400, 'source', 'name the data source (where this data comes from)');
  if (source.length > 200) return refuse(400, 'source', 'source must be under 200 characters');

  const schema = db.schemaOf(c);
  const contributor = contributorOf(body.contributor);
  if (contributor === undefined) return refuse(400, 'body', CONTRIBUTOR_TOO_LONG);
  // Import is admin-only, so this is always the owner's own data → published
  // immediately (no self-approval; that was the "bulk uploads stuck pending" bug).
  const status = recordStatusFor(true, c.moderation);

  const errors: Array<{ index: number; error: string }> = [];
  const rows: db.NewRecordRow[] = [];
  const rowIndex: number[] = []; // rows[k] came from recs[rowIndex[k]]
  const firstRowOf = new Map<string, number>(); // client_id → the row that carried it first
  for (let i = 0; i < recs.length; i++) {
    const r = recs[i] as { geometry?: unknown; properties?: unknown; client_id?: unknown };
    const clientId = r?.client_id;
    if (clientId !== undefined && !(typeof clientId === 'string' && clientId.length > 0 && clientId.length <= IMPORT_CLIENT_ID_MAX && !CONTROL_CHARS.test(clientId))) {
      errors.push({ index: i, error: `client_id must be text of 1 to ${IMPORT_CLIENT_ID_MAX} characters` }); continue;
    }
    if (typeof clientId === 'string') {
      const first = firstRowOf.get(clientId);
      if (first !== undefined) { errors.push({ index: i, error: `client_id ${JSON.stringify(clientId)} repeats row ${first + 1}` }); continue; }
    }
    const shape = checkGeometry(r?.geometry);
    if (!shape.ok) { errors.push({ index: i, error: shape.error }); continue; }
    if (!geometryAllowed(r.geometry, schema.geometry)) { errors.push({ index: i, error: `geometry not allowed here` }); continue; }
    const v = validateRecordProperties(schema.fields, r?.properties);
    if (!v.ok) { errors.push({ index: i, error: v.error }); continue; }
    rows.push({
      id: nanoid(10), collectionId: id, status,
      geometry: JSON.stringify(r.geometry), properties: JSON.stringify(v.properties),
      admin_ctx: null, contributor,
      edit_token_hash: await hashToken(generateRecordToken()), // discarded — no owner
      ip_hash: ipHash, source, // per-record provenance
      import_client_id: clientId ?? null,
    });
    rowIndex.push(i);
    if (typeof clientId === 'string') firstRowOf.set(clientId, i);
  }

  // Rows the browser could not send (e.g. no coordinates): counted in the log
  // so the whole file is accounted for, not just what reached the server.
  const skipped = body.client_skipped as { count?: unknown; reasons?: unknown } | undefined;
  const finiteCount = (n: unknown): number => (typeof n === 'number' && Number.isFinite(n) && n > 0 ? Math.min(Math.floor(n), 1_000_000) : 0);
  const skippedCount = finiteCount(skipped?.count);
  const skippedReasons = Array.isArray(skipped?.reasons)
    ? (skipped.reasons as Array<{ reason?: unknown; count?: unknown }>)
      .filter((r) => typeof r?.reason === 'string' && finiteCount(r?.count) > 0)
      .slice(0, 20).map((r) => ({ reason: String(r.reason).slice(0, 200), count: finiteCount(r.count) }))
    : [];
  const refused = new Map<string, number>();
  for (const e of errors) refused.set(e.error, (refused.get(e.error) ?? 0) + 1);
  let added = 0, updated = 0, unchanged = 0;
  const describe = (): string => [
    `${added} of ${recs.length + skippedCount} rows in the file added${updated || unchanged ? `, ${updated} updated, ${unchanged} unchanged` : ''}`,
    errors.length ? `refused: ${reasonList([...refused].map(([reason, count]) => ({ reason, count })).sort((a, b) => b.count - a.count))}` : '',
    skippedCount ? `skipped in the browser: ${skippedCount}${skippedReasons.length ? ` (${reasonList(skippedReasons)})` : ''}` : '',
  ].filter(Boolean).join('; ');

  // A file has no answers for fields hidden since, so rows already here keep theirs.
  // A row whose other answers are the same keeps its saved text, so it counts as unchanged.
  const keepSaved = async (chunk: db.NewRecordRow[]): Promise<db.NewRecordRow[]> => {
    if (!hiddenFields(schema.fields).length) return chunk;
    const saved = await db.importedAnswers(env.DB, id, chunk.flatMap((r) => r.import_client_id ?? []));
    return chunk.map((r) => {
      const was = r.import_client_id && saved.get(r.import_client_id);
      if (!was) return r;
      const old = JSON.parse(was) as Record<string, unknown>;
      const same = JSON.stringify(withoutHidden(old, schema.fields)) === r.properties;
      return { ...r, properties: same ? was : JSON.stringify(keepHidden(old, JSON.parse(r.properties), schema.fields)) };
    });
  };

  // One round trip per batch (two when the form has hidden fields). Each upsert returns the record's id if it wrote:
  // the new id = added, an existing one = updated in place, nothing = unchanged.
  // `rows` in each batch numbers the records as sent (1-based), refused ones included in the span.
  const batches: Array<{ rows: string; added: number; updated: number; unchanged: number }> = [];
  for (let i = 0; i < rows.length; i += IMPORT_BATCH) {
    const chunk = rows.slice(i, i + IMPORT_BATCH);
    let results: D1Result[];
    try {
      results = await env.DB.batch((await keepSaved(chunk)).map((r) => db.recordImport(env.DB, r)));
    } catch (e) {
      const msg = (e as Error).message;
      log({ outcome: 'rejected', gate: 'persist', reason: 'database write failed', step: 'write_rows', detail: `${describe()}; failed writing rows ${i + 1}-${i + chunk.length}: ${msg}` });
      return json(500, {
        error: `Only ${added} of ${recs.length} rows were added before the database refused a write. Please try again with the rows that are missing.`,
        imported: added, added, updated, unchanged, total: recs.length, errors, batches, not_saved: rowIndex.slice(i), attempt_id: attemptId,
      });
    }
    const b = { rows: `${rowIndex[i] + 1}-${rowIndex[i + chunk.length - 1] + 1}`, added: 0, updated: 0, unchanged: 0 };
    chunk.forEach((r, k) => {
      const wrote = (results[k]?.results?.[0] as { id?: string } | undefined)?.id;
      if (wrote === undefined) b.unchanged++;
      else if (wrote === r.id) b.added++;
      else b.updated++;
    });
    batches.push(b);
    added += b.added; updated += b.updated; unchanged += b.unchanged;
  }
  if (added || updated) await db.touchCollection(env.DB, id);
  const saved = rows.length > 0;
  log({ outcome: saved ? 'ok' : 'rejected', gate: saved ? null : 'schema', detail: describe() });
  // `imported` is the count added (its meaning before updates existed).
  return json(200, { imported: added, added, updated, unchanged, total: recs.length, errors, batches, attempt_id: attemptId });
}
