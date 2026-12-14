// Server-side submission validator. Pure orchestrator over injected gate deps
// (captcha verify, rate-limit check, duplicate lookup) so it can be unit-tested
// without a live D1 / Turnstile.

import { detectCRS, validate as validateFC, type FC } from '../../src/validate';
import { isOpenLicence } from '../../../shared/licences.mjs';
import { isTheme, THEME_IDS } from '../../../shared/themes.mjs';

export type SubmissionInput = {
  turnstileToken: string;
  ipHash: string;
  filename: string;
  bytes: number;
  contentHash: string;
  fc: FC;
  rawJson?: unknown;
  name: string;
  description: string | null;
  category: string;
  license: string;
  attribution: string;
  /** When isOriginal=false, sourceUrl must be http/https. When true, free
   *  text 'method' string (optional, ≤500 chars). */
  sourceUrl: string;
  isOriginal: boolean;
};

export type GateResult = {
  ok: boolean;
  warn?: boolean;
  reason?: string;
  info?: Record<string, unknown>;
};

export type ValidationReport = Record<string, GateResult>;

export type Rejection = { accept: false; report: ValidationReport; reason: string };

export type ValidationResult =
  | { accept: true; report: ValidationReport }
  | Rejection;

export type ValidationDeps = {
  verifyCaptcha: (token: string) => Promise<boolean>;
  checkRate: (ipHash: string) => Promise<{ ok: boolean; retryAfter?: number }>;
  findDuplicate: (contentHash: string) => Promise<string | null>;
};

/** What a Worker (128 MB) can read and JSON-parse; the largest submission so far was 14 MB. */
export const MAX_SUBMIT_BYTES = 25 * 1024 * 1024;
/** The most a whole submit request may declare: the file plus the browser's
 *  fc_json and the form fields. Bodies are refused above this before they are read. */
export const MAX_SUBMIT_BODY_BYTES = MAX_SUBMIT_BYTES + 1024 * 1024;
/** The largest fc_json (the FeatureCollection the browser parsed from a
 *  KML/KMZ/GPX/TCX/Parquet file) that is JSON-parsed. Not 4x the file limit:
 *  it rides in the same body as the file, which is refused over
 *  MAX_SUBMIT_BODY_BYTES, so a larger cap could never be reached. The same
 *  budget as a GeoJSON file, so either way the Worker parses at most 25 MB. */
export const MAX_FC_JSON_BYTES = MAX_SUBMIT_BYTES;
/** The file types a submission may be (the 415 lists them in this order). */
export const SUBMIT_EXTENSIONS: ReadonlySet<string> = new Set(['geojson', 'json', 'kml', 'kmz', 'gpx', 'tcx', 'parquet']);
const MIN_NAME = 3;
const MAX_NAME = 120;
/** The form's maxlength on the description; a request that skips the form is held to it too. */
const MAX_DESCRIPTION = 500;
const MIN_ATTRIB = 3;
const MAX_ATTRIB = 200;
const MIN_VALID_RATIO = 0.95;

const OK_CRS = new Set([
  'urn:ogc:def:crs:OGC:1.3:CRS84',
  'urn:ogc:def:crs:OGC:1.3:CRS:84',
  'urn:ogc:def:crs:EPSG::4326',
  'EPSG:4326',
]);

export function extOf(filename: string): string | null {
  const m = filename.toLowerCase().match(/\.([a-z0-9]+)$/);
  return m ? m[1] : null;
}

function hasControlChars(s: string): boolean {
  return /[\x00-\x1F\x7F]/.test(s);
}

function reject(report: ValidationReport, gate: string, reason: string): Rejection {
  report[gate] = { ...(report[gate] ?? { ok: false }), ok: false, reason };
  return { accept: false, report, reason };
}

/** The cheap gates (captcha, size, rate limit), run before the upload is read
 *  or parsed. Returns the rejection, or the passing report to hand to
 *  validateSubmission (the Turnstile token is single-use: never verify twice). */
export async function gateSubmission(
  input: Pick<SubmissionInput, 'turnstileToken' | 'ipHash' | 'bytes'>,
  deps: Pick<ValidationDeps, 'verifyCaptcha' | 'checkRate'>,
): Promise<{ rejected: Rejection } | { passed: ValidationReport }> {
  const report: ValidationReport = {};
  const captchaOk = await deps.verifyCaptcha(input.turnstileToken);
  report.captcha = { ok: captchaOk };
  if (!captchaOk) return { rejected: reject(report, 'captcha', 'captcha failed') };

  // Size before the rate limit, so an oversized file takes nothing from the allowance.
  if (input.bytes > MAX_SUBMIT_BYTES) {
    report.size = { ok: false, info: { bytes: input.bytes } };
    return { rejected: reject(report, 'size', 'size too large') };
  }
  report.size = { ok: true, info: { bytes: input.bytes } };

  // Taken last: the caller gives it back (refundRateLimit) when a later check refuses the submission.
  const rate = await deps.checkRate(input.ipHash);
  report.rateLimit = {
    ok: rate.ok,
    info: rate.retryAfter ? { retryAfter: rate.retryAfter } : undefined,
  };
  if (!rate.ok) return { rejected: reject(report, 'rateLimit', 'rate limit exceeded') };
  return { passed: report };
}

export async function validateSubmission(
  input: SubmissionInput,
  deps: ValidationDeps,
  gated?: ValidationReport,
): Promise<ValidationResult> {
  let report: ValidationReport;
  if (gated) report = { ...gated };
  else {
    const g = await gateSubmission(input, deps);
    if ('rejected' in g) return g.rejected;
    report = g.passed;
  }

  if (
    input.filename.length < 1 ||
    input.filename.length > 255 ||
    hasControlChars(input.filename)
  ) {
    report.filename = { ok: false };
    return reject(report, 'filename', 'filename invalid');
  }
  report.filename = { ok: true };

  const ext = extOf(input.filename);
  if (!ext || !SUBMIT_EXTENSIONS.has(ext)) {
    report.format = { ok: false, info: ext ? { ext } : undefined };
    return reject(report, 'format', 'format unsupported');
  }
  report.format = { ok: true, info: { ext } };

  if (
    input.name.length < MIN_NAME ||
    input.name.length > MAX_NAME ||
    hasControlChars(input.name)
  ) {
    report.name = { ok: false };
    return reject(report, 'name', 'name invalid');
  }
  report.name = { ok: true };

  if (input.description && input.description.length > MAX_DESCRIPTION) {
    return reject(report, 'description', `description too long (max ${MAX_DESCRIPTION} chars)`);
  }

  // A theme /layers knows (shared/themes.json). The input is never echoed: the
  // reason picks the status code by its words (submit.ts codeForReason).
  if (!isTheme(input.category)) {
    report.category = { ok: false };
    return reject(report, 'category', `unknown theme; use one of: ${THEME_IDS.join(', ')}`);
  }
  report.category = { ok: true };

  if (!isOpenLicence(input.license)) {
    report.license = { ok: false };
    return reject(report, 'license', 'licence not on allow-list');
  }
  report.license = { ok: true };

  if (
    input.attribution.length < MIN_ATTRIB ||
    input.attribution.length > MAX_ATTRIB ||
    /^https?:\/\//i.test(input.attribution)
  ) {
    report.attribution = { ok: false };
    return reject(report, 'attribution', 'attribution invalid');
  }
  report.attribution = { ok: true };

  if (input.isOriginal) {
    // Original work: sourceUrl is free-text 'method'. Optional, length-capped.
    if (input.sourceUrl && input.sourceUrl.length > 500) {
      report.sourceUrl = { ok: false };
      return reject(report, 'sourceUrl', 'method description too long (max 500 chars)');
    }
    report.sourceUrl = { ok: true, info: { mode: 'original' } };
  } else {
    let sourceOk = false;
    try {
      const u = new URL(input.sourceUrl);
      sourceOk = u.protocol === 'http:' || u.protocol === 'https:';
    } catch {
      sourceOk = false;
    }
    if (!sourceOk) {
      report.sourceUrl = { ok: false };
      return reject(report, 'sourceUrl', 'source URL invalid');
    }
    report.sourceUrl = { ok: true };
  }

  const declared = detectCRS(input.rawJson);
  if (declared && !OK_CRS.has(declared)) {
    report.crs = { ok: false, info: { declared } };
    return reject(report, 'crs', 'CRS not EPSG:4326');
  }
  report.crs = { ok: true, info: declared ? { declared } : undefined };

  const v = validateFC(input.fc, input.rawJson);
  const total = v.count;
  const valid = total - v.invalid;
  const ratio = total > 0 ? valid / total : 0;
  if (total === 0 || ratio < MIN_VALID_RATIO) {
    report.geometry = { ok: false, info: { total, valid, ratio, byType: v.byType } };
    return reject(report, 'geometry', 'geometry validity below 95%');
  }
  report.geometry = { ok: true, info: { total, valid, ratio, byType: v.byType } };

  report.extent = {
    ok: true,
    warn: v.outsideIndia > 0,
    info: { outsideIndia: v.outsideIndia, bbox: v.bbox },
  };

  // A byte-identical file already accepted => hard reject. Keys on content_hash,
  // so a double-tap / retry can't create a second community entry, while an
  // edited dataset (new bytes => new hash) still lands. matchId is kept on the
  // report so the client can point the user at the existing submission.
  const matchId = await deps.findDuplicate(input.contentHash);
  if (matchId) {
    report.duplicate = { ok: false, info: { matchId } };
    return reject(report, 'duplicate', 'duplicate of an already-accepted submission');
  }
  report.duplicate = { ok: true };

  return { accept: true, report };
}
