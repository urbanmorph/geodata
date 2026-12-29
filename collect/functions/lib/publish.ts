// Publishing a map's approved points to the bharatlas catalogue.

import type { Env } from '../types';
import { json } from './http';
import { generateToken, tokenPrefix, hashToken } from './tokens';
import { adminMap } from './auth';
import { nanoid, secretName, sha256Hex, persistSubmission, tokenInsert } from './reuse';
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

/** The most approved points one publish takes. */
export const PUBLISH_MAX_POINTS = 100_000;
/** The biggest file one publish builds. It is built in memory (as pieces, then
 *  joined for its hash and upload), so this keeps a publish well inside a
 *  Worker's 128 MB. */
export const PUBLISH_MAX_BYTES = 32_000_000;
/** Points read per query while building the file. */
const PUBLISH_PAGE = 2000;
export type PublishLimits = { maxBytes?: number; pageSize?: number };

/** Publish a map to the catalog. Every exit is logged with a reference
 *  (attempt_id) that is also returned (see withAttempt). */
export async function publish(env: Env, req: Request, id: string, defer?: Defer, limits: PublishLimits = {}): Promise<Response> {
  return withAttempt(defer, env, 'publish', id, { started: Date.now() },
    'Something went wrong on our side and the map was not published. Please try again.',
    (a) => publishMap(env, req, id, a, limits));
}

type Built = { bytes: Uint8Array; featureCount: number; contributors: (string | null)[]; sources: (string | null)[]; geomTypes: string };

/** The map's approved points as one GeoJSON file, read a page at a time and
 *  written as it goes; null once it would pass `maxBytes`. Byte for byte what
 *  JSON.stringify of the whole FeatureCollection gives, so a republish with
 *  nothing new has the same hash. */
async function buildFile(env: Env, id: string, fields: Field[], origin: string, maxBytes: number, pageSize: number): Promise<Built | null> {
  const enc = new TextEncoder();
  const parts = [enc.encode('{"type":"FeatureCollection","features":[')];
  const tail = enc.encode(']}');
  let size = parts[0].byteLength + tail.byteLength;
  const contributors: (string | null)[] = [];
  const sources: (string | null)[] = [];
  const geomTypes = new Set<string>();
  let count = 0;
  for (let after: db.RecordCursor | undefined; ;) {
    const page = await db.publishedPage(env.DB, id, pageSize, after);
    for (const r of page) {
      const geometry = JSON.parse(r.geometry) as { type: string };
      // Flatten locate enrichment into the published properties (state, district…),
      // so the catalogue layer is filterable by admin area. Author fields win on any
      // key collision; enrichment only fills keys the author did not define.
      // added_at: when the point was captured; an author field of that name wins.
      // Hidden fields stay in the map's data but are not published.
      const feature = {
        type: 'Feature' as const,
        geometry,
        properties: { added_at: addedAt(r.captured_at, r.created_at), ...derivedColumns(r), ...mergeAdminCtx(publishedAnswers(fields, withoutHidden(JSON.parse(r.properties), fields), origin), r.admin_ctx) },
      };
      const piece = enc.encode((count ? ',' : '') + JSON.stringify(feature));
      size += piece.byteLength;
      if (size > maxBytes) return null;
      parts.push(piece);
      count++;
      // Imported records are credited via their source, not the contributor tally;
      // field records (no source) feed the contributor credit.
      if (!r.source) contributors.push(r.contributor);
      sources.push(r.source);
      geomTypes.add(geometry.type);
    }
    if (page.length < pageSize) break;
    const last = page[page.length - 1];
    after = { created_at: last.created_at, id: last.id };
  }
  parts.push(tail);
  const bytes = new Uint8Array(size);
  let at = 0;
  for (const p of parts) { bytes.set(p, at); at += p.byteLength; }
  return { bytes, featureCount: count, contributors, sources, geomTypes: [...geomTypes].join(',') };
}

async function publishMap(env: Env, req: Request, id: string, { attemptId, log, refuse }: Attempt, limits: PublishLimits): Promise<Response> {
  const c = await adminMap(env, req, id, refuse);
  if (c instanceof Response) return c;

  // Every approved point goes into one file, so a map over a limit is refused
  // rather than published with points cut off.
  const { published } = await db.statusCounts(env.DB, id);
  if (published === 0) return refuse(409, 'empty', 'nothing approved to publish yet');
  if (published > PUBLISH_MAX_POINTS) {
    return refuse(413, 'too_large', `too many approved points to publish at once (${published}; the limit is ${PUBLISH_MAX_POINTS}). Ask us to publish it for you.`);
  }
  const maxBytes = limits.maxBytes ?? PUBLISH_MAX_BYTES;
  const built = await buildFile(env, id, db.schemaOf(c).fields, new URL(req.url).origin, maxBytes, limits.pageSize ?? PUBLISH_PAGE);
  if (!built) {
    return refuse(413, 'too_large', `This map is too large to publish in one go (its file would be over ${Math.floor(maxBytes / 1_000_000)} MB). Ask us to publish it for you.`);
  }
  const { bytes, featureCount } = built;
  const contentHash = await sha256Hex(bytes.buffer as ArrayBuffer);

  // R6: nothing new since the last version: the same points (byte-identical) and
  // the same details, so a corrected name or description still goes out. Most often
  // a publish sent again because its reply was lost: answer with the submission
  // it made, and a new admin token for it (only its hash was kept), instead of
  // a refusal that loses that token for good.
  const version = await db.nextVersion(env.DB, id);
  const last = version > 1 ? await db.publicationOf(env.DB, id, version - 1) : null;
  const category = db.schemaOf(c).category || 'other';
  const sameDetails = (p: db.PublicationRow): boolean => p.status === null // its submission was removed: nothing to compare
    || (p.name === c.name && (p.description ?? '') === (c.description ?? '') && p.category === category && p.license === c.license && (p.data_year ?? '') === (c.data_year ?? ''));
  if (last && last.content_hash === contentHash && sameDetails(last)) {
    if (!last.status) return refuse(409, 'unchanged', `nothing new since v${version - 1}`); // its submission was removed
    const token = generateToken('admin');
    await tokenInsert(env.DB, { submissionId: last.submission_id, tokenPrefix: tokenPrefix(token), tokenHash: await hashToken(token), permission: 'admin' }).run();
    log({ outcome: 'ok', submission_id: last.submission_id, detail: `unchanged since v${version - 1}: same submission, new admin token` });
    return json(200, {
      attempt_id: attemptId,
      version: version - 1,
      submission_id: last.submission_id,
      feature_count: last.feature_count,
      attribution: last.attribution_snapshot,
      status: last.status,
      unchanged: true,
      message: `Nothing new since v${version - 1}, so nothing was sent again. This is the submission from then.`,
      admin_token: token,
    });
  }

  const attribution = composeAttribution(c.name, c.license, built.contributors, built.sources);

  const submissionId = nanoid(10);
  const folder = `community/${submissionId}/${secretName()}`; // private until accepted (secretName)
  const r2Key = `${folder}/${submissionId}.geojson`;
  const contributorsKey = `${folder}/contributors.json`;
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
        category,
        license: c.license,
        attribution: attribution.line,
        source_url: mapUrl('https://collect.bharatlas.com', id),
        data_year: c.data_year,
        contact_email: null, // a collect map is reached through its own admin link
        is_original: 1,
        format: 'geojson',
        bytes: bytes.byteLength,
        feature_count: featureCount,
        geometry_types: built.geomTypes,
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
          featureCount,
          contentHash,
          attributionSnapshot: attribution.line,
          r2Key,
        }),
      ],
    },
  );
  if (!outcome.ok && outcome.step === 'write_rows' && /UNIQUE/i.test(outcome.detail) && /publications/.test(outcome.detail)) {
    // Another publish of this map took this version number first (its files were deleted).
    log({ outcome: 'rejected', gate: 'concurrent', reason: 'another publish took this version', submission_id: submissionId, step: outcome.step, detail: outcome.detail, cleanup: outcome.cleanup });
    return json(409, { error: 'Already publishing this map. Try again in a moment.', attempt_id: attemptId });
  }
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
    feature_count: featureCount,
    attribution: attribution.line,
    status: 'pending',
    message: 'Submitted to bharatlas. A curator reviews it before it goes live, so it is not public yet.',
    admin_token: adminToken,
  });
}
