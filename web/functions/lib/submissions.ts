// D1 helpers for the submissions + submission_tokens tables.
// Functions are tiny so tests can mock D1 with a fake prepare/bind/run/first.
import { SUBMISSION_ID, SUBMISSION_VIEW_SQL } from './submissions-sql';

type RunnableD1 = Pick<D1Database, 'prepare'>;

export type SubmissionRow = {
  id: string;
  status: 'pending' | 'accepted' | 'rejected' | 'retracted';
  name: string;
  description: string | null;
  category: string;
  license: string;
  attribution: string;
  /** http(s) URL when is_original=0; free-text 'method' description when 1. */
  source_url: string;
  data_year: number | null;
  /** The contributor's optional email: for the maintainers only, never selected by a public query. */
  contact_email: string | null;
  is_original: 0 | 1;
  format: string;
  bytes: number;
  feature_count: number | null;
  geometry_types: string | null;
  content_hash: string | null;
  ip_hash: string;
  validation_report: string | null;
  r2_key: string;
};

/** The INSERT for one submission row, unrun, so it can go in a D1 batch. */
export function submissionInsert(db: RunnableD1, row: SubmissionRow): D1PreparedStatement {
  return db
    .prepare(
      `INSERT INTO submissions
       (id, created_at, status, name, description, category, license, attribution, source_url, data_year, is_original,
        format, bytes, feature_count, geometry_types, content_hash, ip_hash, validation_report, r2_key, contact_email)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    )
    .bind(
      row.id,
      new Date().toISOString(),
      row.status,
      row.name,
      row.description,
      row.category,
      row.license,
      row.attribution,
      row.source_url,
      row.data_year,
      row.is_original,
      row.format,
      row.bytes,
      row.feature_count,
      row.geometry_types,
      row.content_hash,
      row.ip_hash,
      row.validation_report,
      row.r2_key,
      row.contact_email,
    );
}

export type TokenInput = {
  submissionId: string;
  tokenPrefix: string;
  tokenHash: string;
  permission: 'admin' | 'edit' | 'view';
  expiresAt?: string;
};

/** The INSERT for one token row, unrun, so it can go in a D1 batch after its
 *  submission row (submission_tokens has a foreign key to submissions). */
export function tokenInsert(db: RunnableD1, input: TokenInput): D1PreparedStatement {
  const id = crypto.randomUUID();
  return db
    .prepare(
      `INSERT INTO submission_tokens
       (id, submission_id, token_prefix, token_hash, permission, expires_at, created_at)
       VALUES (?, ?, ?, ?, ?, ?, ?)`,
    )
    .bind(
      id,
      input.submissionId,
      input.tokenPrefix,
      input.tokenHash,
      input.permission,
      input.expiresAt ?? null,
      new Date().toISOString(),
    );
}

export async function findDuplicateByHash(
  db: RunnableD1,
  contentHash: string,
): Promise<string | null> {
  const row = (await db
    .prepare(
      `SELECT id FROM submissions WHERE content_hash = ? AND status = 'accepted' LIMIT 1`,
    )
    .bind(contentHash)
    .first()) as { id: string } | null;
  return row?.id ?? null;
}

export type SubmissionView = {
  id: string;
  created_at: string;
  updated_at: string | null;
  status: 'accepted';
  name: string;
  description: string | null;
  category: string;
  license: string;
  attribution: string;
  source_url: string;
  data_year: number | null;
  is_original: 0 | 1;
  format: string;
  bytes: number;
  feature_count: number | null;
  geometry_types: string | null;
  r2_key: string;
};

export async function getSubmissionForView(
  db: RunnableD1,
  id: string,
): Promise<SubmissionView | null> {
  const row = (await db
    .prepare(SUBMISSION_VIEW_SQL)
    .bind(id)
    .first()) as SubmissionView | null;
  return row ?? null;
}

/** The accepted submission `id` names, or null; a malformed id never reaches D1. */
export function acceptedSubmission(db: RunnableD1, id: string): Promise<SubmissionView | null> {
  return SUBMISSION_ID.test(id) ? getSubmissionForView(db, id) : Promise.resolve(null);
}
