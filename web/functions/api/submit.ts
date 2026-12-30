// POST /api/submit — accept a geo file + metadata, run server-side
// moderation, store it completely or not at all (persistSubmission), return
// share URL + admin token (shown once).
//
// Every attempt is logged with a reference (attempt_id) that is returned in
// every response, so a contributor's report can be matched to the exact step
// and error. Nothing escapes as a bare 500.
//
// Format strategy: the browser parses with src/parse-geo.ts and POSTs both
// the raw file (for storage + content hash) and the resulting FeatureCollection
// as `fc_json` for non-trivial formats. For GeoJSON/JSON the file IS the FC
// so the server parses it natively and `fc_json` is ignored.

import type { Env } from './_middleware';
import {
  validateSubmission, gateSubmission, MAX_SUBMIT_BYTES, MAX_SUBMIT_BODY_BYTES, MAX_FC_JSON_BYTES, SUBMIT_EXTENSIONS, extOf,
} from '../lib/validate-server';
import { verifyTurnstile } from '../lib/turnstile';
import { checkRateLimit, refundRateLimit } from '../lib/ratelimit';
import { json as j } from '../lib/http';
import { findByClientKey, findDuplicateByHash, tokenInsert, type KeyedSubmission, type TokenInput } from '../lib/submissions';
import { persistSubmission } from '../lib/persist-submission';
import { mimeFor } from '../../../shared/mime.mjs';
import { cameFrom } from '../../../shared/came-from';
import { generateToken, hashToken, tokenPrefix } from '../lib/tokens';
import {
  nanoid, secretName, sha256Hex, sanitizeFilename, ipHashFor, submitterSalt, parseDataYear, parseContactEmail, parseClientKey,
} from '../lib/submit-helpers';
import { normaliseFC } from '../../src/validate';
import {
  attemptRowFromResult, attemptRowReject, attemptRowReplay, logAttempt, parseErrorSummary, type AttemptRow,
} from '../lib/submit-log';
import { sniffUpload } from '../lib/sniff-upload';

const codeForReason = (reason: string): number => {
  if (/rate/i.test(reason)) return 429;
  if (/size/i.test(reason)) return 413;
  if (/format/i.test(reason)) return 415;
  if (/duplicate/i.test(reason)) return 409;
  return 400;
};

// Shown to the contributor when storage fails: plain, and honest that nothing was kept.
const PERSIST_FAILED =
  "We couldn't save your submission, and nothing was kept. Please try again in a moment. " +
  'If it fails again, send us the reference shown below so we can see what happened.';
// A retried send whose new token could not be written: the submission is kept, and sending again answers with it.
const REPLAY_FAILED =
  "We couldn't finish sending your submission. Please try again in a moment: it will not be saved twice. " +
  'If it fails again, send us the reference shown below.';

/** A send of the same form fill more than this long after the first is refused:
 *  a key that leaked later cannot mint admin tokens for ever. */
export const REPLAY_WINDOW_MS = 24 * 60 * 60 * 1000;

/** Why an earlier submission with this client_key cannot answer this send, or null if it can.
 *  The browser starts a new key after a 409, so "send it again" then works. */
function replayRefusal(prior: KeyedSubmission, contentHash: string, now: number): string | null {
  if (prior.content_hash !== contentHash) {
    return 'This form was already sent with a different file, so it was not saved again. Please send it again.';
  }
  const created = Date.parse(prior.created_at);
  if (!(now - created <= REPLAY_WINDOW_MS)) return 'This form was first sent more than a day ago. Please send it again.';
  return null;
}

const adminTokenRow = async (submissionId: string, token: string): Promise<TokenInput> => ({
  submissionId, tokenPrefix: tokenPrefix(token), tokenHash: await hashToken(token), permission: 'admin',
});

/** What a contributor gets back for a saved submission, first send or replay. */
function savedBody(origin: string, id: string, status: string, adminToken: string, report: unknown) {
  return {
    id,
    status,
    message: 'Submitted for review. A curator approves it before it appears on bharatlas; the link works once it is live.',
    share_url: `${origin}/c/${id}`,
    // After a #, which a browser never sends to a server, so the token stays out of logs.
    admin_url: `${origin}/c/${id}#key=${adminToken}`,
    admin_token: adminToken,
    expires_at: null,
    report,
  };
}

const parsedReport = (raw: string | null): unknown => {
  try {
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
};

export const onRequestPost: PagesFunction<Env> = async (ctx) => {
  const attemptId = `att_${nanoid(10)}`;
  const started = Date.now();
  const log = (row: AttemptRow) =>
    ctx.waitUntil(logAttempt(ctx.env.DB, { ...row, attempt_id: attemptId, duration_ms: Date.now() - started }));
  // Set once the rate limit has counted this send: any refusal or failure after
  // that gives the count back, so a contributor fixing a mistake is not locked out.
  const charged: Charged = { ipHash: null };
  const reply = (status: number, body: Record<string, unknown>) => {
    if (status >= 400 && charged.ipHash) {
      const ipHash = charged.ipHash;
      charged.ipHash = null;
      ctx.waitUntil(refundRateLimit(ctx.env.DB, ipHash).catch((e: Error) =>
        console.error(JSON.stringify({ event: 'submit_rate_refund', outcome: 'failed', attempt_id: attemptId, detail: e.message }))));
    }
    return j(status, { ...body, attempt_id: attemptId });
  };
  try {
    return await handleSubmit(ctx, log, reply, charged);
  } catch (e) {
    const err = e as Error;
    log({ ...attemptRowReject('internal', 'unexpected server error', {}), step: 'internal', detail: err.stack || err.message });
    return reply(500, { error: 'Something went wrong on our side and your submission was not saved. Please try again.' });
  }
};

/** The hashed IP whose rate-limit count this send took, or null when none was taken (or it was given back). */
type Charged = { ipHash: string | null };

async function handleSubmit(
  ctx: Parameters<PagesFunction<Env>>[0],
  log: (row: AttemptRow) => void,
  reply: (status: number, body: Record<string, unknown>) => Response,
  charged: Charged,
): Promise<Response> {
  const ipHash = await ipHashFor(ctx.request, submitterSalt(ctx.env));
  // The body is checked by its declared length before any of it is read, so a
  // huge or open-ended (chunked) upload is never buffered by formData().
  const length = ctx.request.headers.get('content-length');
  if (length === null) {
    log(attemptRowReject('size', 'content-length required', { ipHash }));
    return reply(411, { error: 'content-length required' });
  }
  if (!/^\d{1,12}$/.test(length.trim())) {
    log(attemptRowReject('size', 'invalid content-length', { ipHash }));
    return reply(400, { error: 'invalid content-length' });
  }
  const declared = Number(length);
  if (declared > MAX_SUBMIT_BODY_BYTES) {
    log(attemptRowReject('size', 'size too large', { ipHash, bytes: declared }));
    return reply(413, { error: 'size too large', limit_bytes: MAX_SUBMIT_BYTES });
  }
  let form: FormData;
  try {
    form = await ctx.request.formData();
  } catch (e) {
    log({ ...attemptRowReject('body', 'invalid multipart body', { ipHash }), detail: (e as Error).message });
    return reply(400, { error: 'invalid multipart body' });
  }

  // workers-types declares FormData.get as string-only; a multipart file part is a File.
  const file = form.get('file') as unknown;
  if (!(file instanceof File)) {
    log(attemptRowReject('file', 'missing file', { ipHash }));
    return reply(400, { error: 'missing file' });
  }

  const f = (k: string) => ((form.get(k) as string) || '').trim();
  const turnstileToken = f('turnstile_token');
  const name = f('name');
  const description = f('description') || null;
  const category = f('category');
  const license = f('license');
  const attribution = f('attribution');
  const sourceUrl = f('source_url');
  const dataYear = parseDataYear(f('data_year'));
  const contactEmail = parseContactEmail(f('contact_email'));
  const isOriginal = f('is_original') === '1';
  const clientKey = parseClientKey(f('client_key'));
  for (const bad of [dataYear, contactEmail, clientKey]) {
    if (bad instanceof Error) {
      log(attemptRowReject('fields', bad.message, { ipHash }));
      return reply(400, { error: bad.message });
    }
  }

  const filename = sanitizeFilename(file.name);
  const ext = extOf(filename) ?? '';

  const logMeta = { ext, bytes: file.size, ipHash };

  if (!SUBMIT_EXTENSIONS.has(ext)) {
    log(attemptRowReject('format', `unsupported extension .${ext}`, logMeta));
    return reply(415, {
      error: `unsupported file extension .${ext}; accepts: ${[...SUBMIT_EXTENSIONS].join(', ')}`,
    });
  }

  // Captcha, rate limit and size before the file is read, hashed or parsed.
  const deps = {
    verifyCaptcha: (t: string) => verifyTurnstile(t, ctx.env.TURNSTILE_SECRET || ''),
    checkRate: (ip: string) => checkRateLimit(ctx.env.DB, ip),
    findDuplicate: (h: string) => findDuplicateByHash(ctx.env.DB, h),
  };
  const gate = await gateSubmission({ turnstileToken, ipHash, bytes: file.size }, deps);
  if ('rejected' in gate) {
    log(attemptRowFromResult(gate.rejected, logMeta));
    return reply(codeForReason(gate.rejected.reason), { error: gate.rejected.reason, report: gate.rejected.report });
  }
  charged.ipHash = ipHash;

  const bytes = await file.arrayBuffer();
  // The raw file is stored as sent and baked later by GDAL, which reads by content.
  const notLike = sniffUpload(ext, new Uint8Array(bytes));
  if (notLike) {
    const error = `the file does not look like a .${ext} file: it ${notLike}`;
    log(attemptRowReject('format', error, logMeta));
    return reply(400, { error });
  }
  const contentHash = await sha256Hex(bytes);
  const origin = new URL(ctx.request.url).origin;

  // A send of a form fill that was already saved (its reply was lost): answer
  // with that submission and a fresh admin token, and store nothing again.
  const clientKeyHash = typeof clientKey === 'string' ? await sha256Hex(clientKey) : null;
  const replay = async (prior: KeyedSubmission, step: 'replay' | 'replay_race', cleanup: string | null) => {
    const refused = replayRefusal(prior, contentHash, Date.now());
    if (refused) {
      log({ ...attemptRowReject('client_key', refused, logMeta), submission_id: prior.id, step, cleanup });
      return reply(409, { error: refused });
    }
    const adminToken = generateToken('admin');
    try {
      await tokenInsert(ctx.env.DB, await adminTokenRow(prior.id, adminToken)).run();
    } catch (e) {
      log({
        ...attemptRowReject('persist', 'could not write the admin token for a replay', logMeta),
        submission_id: prior.id, step: `${step}_token`, detail: (e as Error).message, cleanup,
      });
      return reply(500, { error: REPLAY_FAILED });
    }
    log(attemptRowReplay(logMeta, prior.id, step, cleanup));
    return reply(200, { ...savedBody(origin, prior.id, prior.status, adminToken, parsedReport(prior.validation_report)), replayed: true });
  };
  if (clientKeyHash) {
    const prior = await findByClientKey(ctx.env.DB, clientKeyHash);
    if (prior) return replay(prior, 'replay', null);
  }

  let rawJson: unknown;
  let fc: ReturnType<typeof normaliseFC>;
  try {
    let text: string;
    if (ext === 'geojson' || ext === 'json') {
      text = new TextDecoder().decode(bytes);
    } else {
      // Browser parsed it; trust the FC the client sent.
      const fcField = form.get('fc_json') as unknown;
      // Held to the parse budget before it is decoded or parsed (a string's length is at most its UTF-8 bytes).
      const fcBytes = fcField instanceof File ? fcField.size : typeof fcField === 'string' ? fcField.length : 0;
      if (fcBytes > MAX_FC_JSON_BYTES) {
        log(attemptRowReject('size', 'fc_json too large', { ...logMeta, bytes: fcBytes }));
        return reply(413, { error: 'fc_json too large', limit_bytes: MAX_FC_JSON_BYTES });
      }
      text = fcField instanceof File ? await fcField.text() : typeof fcField === 'string' ? fcField : '';
      if (!text) {
        log(attemptRowReject('parse', 'missing fc_json for non-GeoJSON upload', logMeta));
        return reply(400, { error: 'missing fc_json for non-GeoJSON upload' });
      }
    }
    rawJson = JSON.parse(text);
    fc = normaliseFC(rawJson);
  } catch (e) {
    log({ ...attemptRowReject('parse', 'failed to parse FeatureCollection', logMeta), detail: parseErrorSummary(e) });
    return reply(400, { error: 'failed to parse FeatureCollection', detail: (e as Error).message });
  }

  const result = await validateSubmission(
    {
      turnstileToken,
      ipHash,
      filename,
      bytes: file.size,
      contentHash,
      fc,
      rawJson,
      name,
      description,
      category,
      license,
      attribution,
      sourceUrl,
      isOriginal,
    },
    deps,
    gate.passed,
  );

  if (!result.accept) {
    log(attemptRowFromResult(result, logMeta));
    return reply(codeForReason(result.reason), { error: result.reason, report: result.report });
  }

  const id = nanoid(10);
  const adminToken = generateToken('admin');
  const r2Key = `community/${id}/${secretName()}/${filename}`; // private until accepted (secretName)
  const byType = (result.report.geometry?.info?.byType as Record<string, number>) || {};
  const geometryTypes = Object.keys(byType).join(',');

  const outcome = await persistSubmission(
    { r2: ctx.env.R2, db: ctx.env.DB },
    {
      files: [{
        key: r2Key,
        body: bytes,
        httpMetadata: { contentType: mimeFor(ext), contentDisposition: `attachment; filename="${filename}"` },
      }],
      submission: {
        id,
        // Awaits a human curator's review before it goes live in the catalog.
        // Nothing is auto-approved: a curator accepts it via scripts/moderate_submission.py.
        status: 'pending',
        name,
        description,
        category,
        license,
        attribution,
        source_url: sourceUrl,
        data_year: dataYear as number | null,
        contact_email: contactEmail as string | null,
        is_original: isOriginal ? 1 : 0,
        format: ext,
        bytes: file.size,
        feature_count: fc.features.length,
        geometry_types: geometryTypes || null,
        content_hash: contentHash,
        ip_hash: ipHash,
        validation_report: JSON.stringify(result.report),
        r2_key: r2Key,
        client_key_hash: clientKeyHash,
        came_from: cameFrom(f('came_from')),
      },
      adminToken: await adminTokenRow(id, adminToken),
    },
  );
  // A parallel send of the same fill committed first: the unique index refused
  // this row and persistSubmission deleted this send's file. Answer as a replay.
  if (!outcome.ok && outcome.step === 'write_rows' && clientKeyHash) {
    const prior = await findByClientKey(ctx.env.DB, clientKeyHash).catch(() => null);
    if (prior) return replay(prior, 'replay_race', outcome.cleanup);
  }
  if (!outcome.ok) {
    log({
      ...attemptRowReject('persist', 'could not save the submission', logMeta),
      submission_id: id, step: outcome.step, detail: outcome.detail, cleanup: outcome.cleanup,
    });
    return reply(500, { error: PERSIST_FAILED });
  }

  log({ ...attemptRowFromResult(result, logMeta), submission_id: id, detail: outcome.warning ?? null });

  return reply(200, savedBody(origin, id, 'pending', adminToken, result.report));
}

export const onRequest: PagesFunction<Env> = async () =>
  j(405, { error: 'method not allowed', status: 405 });
