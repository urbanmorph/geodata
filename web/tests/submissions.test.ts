import { describe, it, expect, vi } from 'vitest';
import {
  submissionInsert,
  tokenInsert,
  findDuplicateByHash,
  getSubmissionForView,
  acceptedSubmission,
  type SubmissionRow,
} from '../functions/lib/submissions';
import { sqliteD1 } from './helpers/sqlite-d1';

type SubRow = SubmissionRow & { created_at: string; rejection_reason: string | null };
type TokRow = { submission_id: string; token_prefix: string; token_hash: string; permission: string; is_active: number; expires_at: string | null };

// The real schema (web/migrations) behind D1: a new submissions column fails
// here instead of being ignored by a hand-written fake.
function fakeD1() {
  const d1 = sqliteD1();
  return Object.assign(d1, {
    sub: (id: string) => d1.raw.prepare('SELECT * FROM submissions WHERE id = ?').get(id) as SubRow | undefined,
    tokens: () => d1.raw.prepare('SELECT * FROM submission_tokens').all() as TokRow[],
  });
}

const baseRow = (): SubmissionRow => ({
  id: 'abc1234567',
  status: 'accepted',
  name: 'Mumbai bike lanes',
  description: 'BBMP bike infra',
  category: 'infrastructure',
  license: 'CC-BY-4.0',
  attribution: 'BBMP Open Data Portal',
  source_url: 'https://example.com/data',
  data_year: 2024,
  is_original: 0,
  format: 'geojson',
  bytes: 1024,
  feature_count: 234,
  geometry_types: 'Polygon,MultiPolygon',
  content_hash: 'a'.repeat(64),
  ip_hash: 'iphash1',
  validation_report: '{"geometry":{"ok":true}}',
  r2_key: 'community/abc1234567/file.geojson',
});

describe('submissionInsert', () => {
  it('writes a submission row with all fields', async () => {
    const db = fakeD1();
    await submissionInsert(db, baseRow()).run();
    expect(db.raw.prepare('SELECT count(*) AS n FROM submissions').get()).toEqual({ n: 1 });
    const row = db.sub('abc1234567');
    expect(row?.name).toBe('Mumbai bike lanes');
    expect(row?.license).toBe('CC-BY-4.0');
    expect(row?.content_hash).toBe('a'.repeat(64));
    expect(row?.r2_key).toBe('community/abc1234567/file.geojson');
    expect(row?.created_at).toMatch(/^\d{4}-\d{2}-\d{2}T/);
  });

  it('persists the validation_report as JSON text', async () => {
    const db = fakeD1();
    await submissionInsert(db, baseRow()).run();
    const row = db.sub('abc1234567');
    expect(typeof row?.validation_report).toBe('string');
    expect(JSON.parse(row!.validation_report!).geometry.ok).toBe(true);
  });
});

describe('tokenInsert', () => {
  // A token belongs to a submission (foreign key).
  const fakeD1WithSub = async () => { const db = fakeD1(); await submissionInsert(db, baseRow()).run(); return db; };

  it('writes a token row with prefix + hash + permission', async () => {
    const db = await fakeD1WithSub();
    await tokenInsert(db, {
      submissionId: 'abc1234567',
      tokenPrefix: 'adm_xxxx',
      tokenHash: 'b'.repeat(64),
      permission: 'admin',
    }).run();
    expect(db.tokens()).toHaveLength(1);
    const row = db.tokens()[0];
    expect(row.submission_id).toBe('abc1234567');
    expect(row.token_prefix).toBe('adm_xxxx');
    expect(row.token_hash).toBe('b'.repeat(64));
    expect(row.permission).toBe('admin');
    expect(row.is_active).toBe(1);
  });

  it('accepts an optional expires_at', async () => {
    const db = await fakeD1WithSub();
    const ts = '2099-12-31T23:59:59.000Z';
    await tokenInsert(db, {
      submissionId: 'abc1234567',
      tokenPrefix: 'adm_xxxx',
      tokenHash: 'b'.repeat(64),
      permission: 'admin',
      expiresAt: ts,
    }).run();
    const row = db.tokens()[0];
    expect(row.expires_at).toBe(ts);
  });
});

describe('findDuplicateByHash', () => {
  it('returns the matching submission id when an accepted submission exists', async () => {
    const db = fakeD1();
    await submissionInsert(db, { ...baseRow(), id: 'sub1' }).run();
    const match = await findDuplicateByHash(db, 'a'.repeat(64));
    expect(match).toBe('sub1');
  });

  it('returns null when no match', async () => {
    const db = fakeD1();
    await submissionInsert(db, { ...baseRow(), id: 'sub1' }).run();
    const match = await findDuplicateByHash(db, 'c'.repeat(64));
    expect(match).toBeNull();
  });

  it('ignores rejected / retracted submissions', async () => {
    const db = fakeD1();
    await submissionInsert(db, { ...baseRow(), id: 'sub1', status: 'rejected' }).run();
    const match = await findDuplicateByHash(db, 'a'.repeat(64));
    expect(match).toBeNull();
  });
});

describe('acceptedSubmission', () => {
  it('a malformed id is null without a query; a well-formed one is looked up', async () => {
    const db = fakeD1();
    await submissionInsert(db, { ...baseRow(), id: 'sub1abcd' }).run();
    const prepare = vi.spyOn(db, 'prepare');
    expect(await acceptedSubmission(db, 'bad id!')).toBeNull();
    expect(prepare).not.toHaveBeenCalled();
    expect((await acceptedSubmission(db, 'sub1abcd'))?.name).toBe('Mumbai bike lanes');
  });
});

describe('getSubmissionForView', () => {
  it('returns the row for an accepted submission', async () => {
    const db = fakeD1();
    await submissionInsert(db, { ...baseRow(), id: 'sub1' }).run();
    const r = await getSubmissionForView(db, 'sub1');
    expect(r?.name).toBe('Mumbai bike lanes');
    expect(r?.r2_key).toBe('community/abc1234567/file.geojson');
    expect(r?.is_original).toBe(0);
  });

  it('preserves is_original=1 round-trip', async () => {
    const db = fakeD1();
    await submissionInsert(db, { ...baseRow(), id: 'sub1', is_original: 1, source_url: 'Hand-digitized in QGIS' }).run();
    const r = await getSubmissionForView(db, 'sub1');
    expect(r?.is_original).toBe(1);
    expect(r?.source_url).toBe('Hand-digitized in QGIS');
  });

  it('returns null for a rejected / retracted submission', async () => {
    const db = fakeD1();
    await submissionInsert(db, { ...baseRow(), id: 'sub1', status: 'rejected' }).run();
    expect(await getSubmissionForView(db, 'sub1')).toBeNull();
  });

  it('returns null for an unknown id', async () => {
    const db = fakeD1();
    expect(await getSubmissionForView(db, 'missing')).toBeNull();
  });
});
