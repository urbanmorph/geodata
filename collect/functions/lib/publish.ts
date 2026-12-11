// Publishing a map's approved points to the bharatlas catalogue.

import type { Env } from '../types';
import { json } from './http';
import { generateToken, tokenPrefix, hashToken } from './tokens';
import { adminMap } from './auth';
import { nanoid, sha256Hex, persistSubmission } from './reuse';
import * as db from './db';
import type { Field } from '../../src/schema/validate-record';
import { withoutHidden } from '../../src/schema/hidden';
import { mergeAdminCtx } from '../../src/geo/admin-ctx';
import { composeAttribution } from '../../src/publish/attribution';
import { noteColumns, areaColumn, addedAt } from '../../src/export/derived';
import { photoUrl } from './photos';
import { publicNotes } from './ai';
import { mapUrl } from '../../src/map-path';
import { mimeFor } from '../../../shared/mime.mjs';
import { withAttempt, type Attempt, type Defer } from './handler-kit';

/** A point's answers as published: photo ids become their links. */
export function publishedAnswers(fields: Field[], props: Record<string, unknown>, origin: string): Record<string, unknown> {
  const out = { ...props };
  for (const f of fields) if (f.type === 'photo' && Array.isArray(out[f.key])) out[f.key] = (out[f.key] as string[]).map((id) => photoUrl(origin, id));
  return out;
}

/** Columns collect adds to a published point (src/export/derived.ts, the same as
 *  the owner's downloads): accepted notes from its photo, an area's size. Author
 *  fields of the same name win. */
const derivedColumns = (r: { ai: string | null; geometry: string }): Record<string, unknown> =>
  ({ ...noteColumns(publicNotes(r.ai)), ...areaColumn(JSON.parse(r.geometry)) });

// ---- POST /collections/:id/publish -----------------------------------------

/** The most approved points one publish takes (it builds the whole file in memory). */
export const PUBLISH_MAX_POINTS = 100_000;

/** Publish a map to the catalog. Every exit is logged with a reference
 *  (attempt_id) that is also returned (see withAttempt). */
export async function publish(env: Env, req: Request, id: string, defer?: Defer): Promise<Response> {
  return withAttempt(defer, env, 'publish', id, { started: Date.now() },
    'Something went wrong on our side and the map was not published. Please try again.',
    (a) => publishMap(env, req, id, a));
}

async function publishMap(env: Env, req: Request, id: string, { attemptId, log, refuse }: Attempt): Promise<Response> {
  const c = await adminMap(env, req, id, refuse);
  if (c instanceof Response) return c;

  // Every approved point goes into one file built in memory, so a map over the
  // limit is refused rather than published with points cut off.
  const { published } = await db.statusCounts(env.DB, id);
  if (published === 0) return refuse(409, 'empty', 'nothing approved to publish yet');
  if (published > PUBLISH_MAX_POINTS) {
    return refuse(413, 'too_large', `too many approved points to publish at once (${published}; the limit is ${PUBLISH_MAX_POINTS}). Ask us to publish it for you.`);
  }
  const rows = await db.listRecords(env.DB, id, { status: 'published', limit: PUBLISH_MAX_POINTS });
  const fields = db.schemaOf(c).fields;
  const origin = new URL(req.url).origin;

  // Flatten locate enrichment into the published properties (state, district…),
  // so the catalogue layer is filterable by admin area. Author fields win on any
  // key collision; enrichment only fills keys the author did not define.
  const features = rows.map((r) => ({
    type: 'Feature' as const,
    geometry: JSON.parse(r.geometry),
    // added_at: when the point was captured; an author field of that name wins.
    // Hidden fields stay in the map's data but are not published.
    properties: { added_at: addedAt(r.captured_at, r.created_at), ...derivedColumns(r), ...mergeAdminCtx(publishedAnswers(fields, withoutHidden(JSON.parse(r.properties), fields), origin), r.admin_ctx) },
  }));
  const fc = { type: 'FeatureCollection', features };
  const bytes = new TextEncoder().encode(JSON.stringify(fc));
  const contentHash = await sha256Hex(bytes.buffer as ArrayBuffer);

  // R6: refuse a republish with byte-identical content ("nothing new since v{N}").
  const version = await db.nextVersion(env.DB, id);
  if (version > 1) {
    if ((await db.publicationHash(env.DB, id, version - 1)) === contentHash) return refuse(409, 'unchanged', `nothing new since v${version - 1}`);
  }

  // Imported records are credited via their source, not the contributor tally;
  // field records (no source) feed the contributor credit.
  const attribution = composeAttribution(
    c.name, c.license,
    rows.filter((r) => !r.source).map((r) => r.contributor),
    rows.map((r) => r.source),
  );
  const geomTypes = [...new Set(features.map((f) => (f.geometry as { type: string }).type))].join(',');

  const submissionId = nanoid(10);
  const r2Key = `community/${submissionId}/${submissionId}.geojson`;
  const contributorsKey = `community/${submissionId}/contributors.json`;
  const adminToken = generateToken('admin');

  // Everything or nothing: both files, then the submission, its admin token,
  // the collection link and the publication in one D1 transaction.
  const outcome = await persistSubmission(
    { r2: env.R2, db: env.DB },
    {
      files: [
        {
          key: r2Key,
          body: bytes.buffer as ArrayBuffer,
          httpMetadata: { contentType: mimeFor('geojson'), contentDisposition: `attachment; filename="${submissionId}.geojson"` },
        },
        {
          key: contributorsKey,
          body: JSON.stringify({
            attribution: attribution.line,
            contributors: attribution.contributors,
            sources: attribution.sources,
            collection_url: mapUrl(new URL(req.url).origin, id),
            version,
          }),
          httpMetadata: { contentType: 'application/json' },
        },
      ],
      submission: {
        id: submissionId,
        // Awaits a curator's review before it goes live in the catalog (no auto-approval).
        status: 'pending',
        name: c.name,
        description: c.description,
        category: db.schemaOf(c).category || 'other',
        license: c.license,
        attribution: attribution.line,
        source_url: mapUrl('https://collect.bharatlas.com', id),
        data_year: c.data_year,
        contact_email: null, // a collect map is reached through its own admin link
        is_original: 1,
        format: 'geojson',
        bytes: bytes.byteLength,
        feature_count: features.length,
        geometry_types: geomTypes,
        content_hash: contentHash,
        ip_hash: c.ip_hash,
        validation_report: null,
        r2_key: r2Key,
      },
      adminToken: {
        submissionId,
        tokenPrefix: tokenPrefix(adminToken),
        tokenHash: await hashToken(adminToken),
        permission: 'admin',
      },
      extra: (d) => [
        db.linkSubmissionStatement(d, submissionId, id, version),
        db.publicationInsert(d, {
          id: nanoid(10),
          collectionId: id,
          version,
          submissionId,
          featureCount: features.length,
          contentHash,
          attributionSnapshot: attribution.line,
          r2Key,
        }),
      ],
    },
  );
  if (!outcome.ok) {
    log({
      outcome: 'rejected', gate: 'persist', reason: 'could not save the publication',
      submission_id: submissionId, step: outcome.step, detail: outcome.detail, cleanup: outcome.cleanup,
    });
    return json(500, {
      error: "We couldn't publish this map, and nothing was kept. Please try again in a moment. " +
        'If it fails again, send us the reference so we can see what happened.',
      attempt_id: attemptId,
    });
  }

  log({ outcome: 'ok', submission_id: submissionId, detail: outcome.warning ?? null });
  return json(200, {
    attempt_id: attemptId,
    version,
    submission_id: submissionId,
    feature_count: features.length,
    attribution: attribution.line,
    status: 'pending',
    message: 'Submitted to bharatlas. A curator reviews it before it goes live, so it is not public yet.',
    admin_token: adminToken,
  });
}
