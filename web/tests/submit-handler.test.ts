import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { sqliteD1 } from './helpers/sqlite-d1';
import { onRequestPost } from '../functions/api/submit';
import { THEME_IDS } from '../../shared/themes.mjs';
import { MAX_FC_JSON_BYTES } from '../functions/lib/validate-server';
import { refundRateLimit } from '../functions/lib/ratelimit';

// End to end through the real /api/submit handler, against the real schema.
// A contributor's submission is saved completely or not at all, every attempt
// (success, failure, malformed request, crash) is logged with a reference the
// contributor sees, and a failure tells them plainly that nothing was kept.

function fakeR2(opts: { failPut?: boolean; failDelete?: boolean } = {}) {
  const objects = new Map<string, number>();
  return {
    objects,
    async put(key: string, body: ArrayBuffer | string) {
      if (opts.failPut) throw new Error('R2 put failed: network connection lost');
      const size = typeof body === 'string' ? body.length : body.byteLength;
      objects.set(key, size);
      return { key, size };
    },
    async delete(keys: string | string[]) {
      if (opts.failDelete) throw new Error('R2 delete failed');
      for (const k of [keys].flat()) objects.delete(k);
    },
  };
}

const GEOJSON = JSON.stringify({
  type: 'FeatureCollection',
  features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [78.13, 20.39] }, properties: { name: 'Yavatmal bus stand' } }],
});

function form(extra: Record<string, string> = {}, fileOverride?: File | null) {
  const fd = new FormData();
  if (fileOverride !== null) fd.set('file', fileOverride ?? new File([GEOJSON], 'yavatmal_bus_stands.geojson'));
  const fields = {
    turnstile_token: 'tok', name: 'Yavatmal bus stands', category: 'transport', license: 'CC0-1.0',
    attribution: 'Field survey', source_url: 'https://example.org/yavatmal', ...extra,
  };
  for (const [k, v] of Object.entries(fields)) fd.set(k, v);
  return fd;
}

/** A POST as a browser sends it: the body serialised, with its content-length
 *  (Node's Request leaves a FormData body's length out). `length` overrides
 *  the header; null leaves it out. */
async function call(body: BodyInit, env: { DB: D1Database; R2: unknown }, length?: string | null) {
  const pending: Promise<unknown>[] = [];
  const draft = new Request('https://bharatlas.com/api/submit', { method: 'POST', body });
  const bytes = await draft.arrayBuffer();
  const headers: Record<string, string> = { 'cf-connecting-ip': '203.0.113.7' };
  const type = draft.headers.get('content-type');
  if (type) headers['content-type'] = type;
  const declared = length === undefined ? String(bytes.byteLength) : length;
  if (declared !== null) headers['content-length'] = declared;
  const request = new Request('https://bharatlas.com/api/submit', { method: 'POST', body: bytes, headers });
  const ctx = { request, env: { ...env, TURNSTILE_SECRET: 's' }, waitUntil: (p: Promise<unknown>) => pending.push(p) };
  const res = await onRequestPost(ctx as never);
  await Promise.all(pending); // let the attempt log land
  return { status: res.status, body: (await res.json()) as Record<string, unknown> };
}

const attempts = (db: D1Database) =>
  db.prepare('SELECT * FROM submit_attempts ORDER BY id').all().then((r) => r.results as Record<string, unknown>[]);
const count = (db: D1Database, table: string) =>
  db.prepare(`SELECT COUNT(*) n FROM ${table}`).first().then((r) => (r as { n: number }).n);

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ success: true }))));
  vi.spyOn(console, 'log').mockImplementation(() => {});
  vi.spyOn(console, 'error').mockImplementation(() => {});
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('/api/submit: file types', () => {
  it.each([
    ['roads.shp', '.shp'],
    ['no_extension', '.'],
  ])('%s is a 415 naming what is accepted', async (name, shown) => {
    const { status, body } = await call(form({}, new File(['x'], name)), { DB: sqliteD1(), R2: fakeR2() });
    expect(status).toBe(415);
    expect(body.error).toBe(`unsupported file extension ${shown}; accepts: geojson, json, kml, kmz, gpx, tcx, parquet`);
  });
});

describe('/api/submit: reading the FeatureCollection', () => {
  const kml = () => new File(['<kml/>'], 'stands.kml');

  it("a non-GeoJSON upload is read from the browser's fc_json", async () => {
    const fd = form({}, kml());
    fd.set('fc_json', GEOJSON);
    const { status } = await call(fd, { DB: sqliteD1(), R2: fakeR2() });
    expect(status).toBe(200);
  });

  it('a .kml whose content is not KML (a GDAL VRT) is a 400, keeps nothing, and is logged', async () => {
    const db = sqliteD1();
    const r2 = fakeR2();
    const vrt = '<OGRVRTDataSource><OGRVRTLayer name="s"><SrcDataSource>/etc/hosts</SrcDataSource></OGRVRTLayer></OGRVRTDataSource>';
    const fd = form({}, new File([vrt], 'stands.kml'));
    fd.set('fc_json', GEOJSON);
    const { status, body } = await call(fd, { DB: db, R2: r2 });
    expect(status).toBe(400);
    expect(String(body.error)).toMatch(/does not look like a \.kml file/);
    expect(await count(db, 'submissions')).toBe(0);
    expect(r2.objects.size).toBe(0);
    expect((await attempts(db))[0]).toMatchObject({ outcome: 'rejected', gate: 'format' });
  });

  it('a non-GeoJSON upload without fc_json is a 400, logged as a parse failure', async () => {
    const db = sqliteD1();
    const { status, body } = await call(form({}, kml()), { DB: db, R2: fakeR2() });
    expect(status).toBe(400);
    expect(body.error).toBe('missing fc_json for non-GeoJSON upload');
    expect((await attempts(db))[0]).toMatchObject({ outcome: 'rejected', gate: 'parse', reason: 'missing fc_json for non-GeoJSON upload' });
  });

  it.each([
    ['GeoJSON that is not JSON', () => form({}, new File(['{not json'], 'x.geojson'))],
    ['an fc_json that is not JSON', () => { const fd = form({}, kml()); fd.set('fc_json', '{nope'); return fd; }],
  ])('%s is a 400 parse failure with the detail logged', async (_n, make) => {
    const db = sqliteD1();
    const { status, body } = await call(make(), { DB: db, R2: fakeR2() });
    expect(status).toBe(400);
    expect(body.error).toBe('failed to parse FeatureCollection');
    const [a] = await attempts(db);
    expect(a).toMatchObject({ outcome: 'rejected', gate: 'parse', reason: 'failed to parse FeatureCollection' });
    expect(a.detail).toBeTruthy();
  });
});

describe('/api/submit', () => {
  it('saves file, submission and admin token, and logs the attempt with its reference', async () => {
    const db = sqliteD1();
    const r2 = fakeR2();
    const { status, body } = await call(form(), { DB: db, R2: r2 });
    expect(status).toBe(200);
    expect(body.attempt_id).toMatch(/^att_/);
    expect(r2.objects.size).toBe(1);
    expect(await count(db, 'submissions')).toBe(1);
    expect(await count(db, 'submission_tokens')).toBe(1);
    const [a] = await attempts(db);
    expect(a).toMatchObject({ outcome: 'accepted', attempt_id: body.attempt_id, submission_id: body.id });
    expect(a.duration_ms).toEqual(expect.any(Number));
  });

  it.each(['administrative', 'corporate-rates', ''])('an unknown theme (%j) is a 400 that lists the themes, and nothing is kept', async (category) => {
    const db = sqliteD1();
    const r2 = fakeR2();
    const { status, body } = await call(form({ category }), { DB: db, R2: r2 });
    expect(status).toBe(400);
    expect(body.error).toBe(`unknown theme; use one of: ${THEME_IDS.join(', ')}`);
    expect(r2.objects.size).toBe(0);
    expect(await count(db, 'submissions')).toBe(0);
  });

  it.each(THEME_IDS)('accepts the theme %s', async (category) => {
    const { status } = await call(form({ category }), { DB: sqliteD1(), R2: fakeR2() });
    expect(status).toBe(200);
  });

  it('keeps nothing when the file cannot be stored, tells the contributor, and logs why', async () => {
    const db = sqliteD1();
    const { status, body } = await call(form(), { DB: db, R2: fakeR2({ failPut: true }) });
    expect(status).toBe(500);
    expect(String(body.error)).toMatch(/nothing was kept.*try again/i);
    expect(body.attempt_id).toMatch(/^att_/);
    expect(await count(db, 'submissions')).toBe(0);
    const [a] = await attempts(db);
    expect(a).toMatchObject({ outcome: 'rejected', gate: 'persist', step: 'store_file', attempt_id: body.attempt_id });
    expect(String(a.detail)).toMatch(/R2 put failed/);
  });

  it('keeps nothing when the rows cannot be written (file deleted), and logs why', async () => {
    const db = sqliteD1();
    db.raw.exec('DROP TABLE submission_tokens');
    const r2 = fakeR2();
    const { status } = await call(form(), { DB: db, R2: r2 });
    expect(status).toBe(500);
    expect(r2.objects.size).toBe(0);
    expect(await count(db, 'submissions')).toBe(0);
    const [a] = await attempts(db);
    expect(a).toMatchObject({ gate: 'persist', step: 'write_rows', cleanup: 'deleted 1 file(s)' });
    expect(String(a.detail)).toMatch(/submission_tokens/);
  });

  it('logs a malformed request and a missing file, with a reference', async () => {
    const db = sqliteD1();
    const bad = await call('not multipart', { DB: db, R2: fakeR2() });
    const nofile = await call(form({}, null), { DB: db, R2: fakeR2() });
    expect([bad.status, nofile.status]).toEqual([400, 400]);
    expect(bad.body.attempt_id).toMatch(/^att_/);
    expect((await attempts(db)).map((a) => a.gate)).toEqual(['body', 'file']);
  });

  it('logs an unexpected exception (e.g. the database failing mid-validation) with its stack', async () => {
    const db = sqliteD1();
    const flaky = {
      batch: db.batch.bind(db),
      prepare: (sql: string) => {
        if (/rate_limits/.test(sql)) throw new Error('D1_ERROR: database overloaded');
        return db.prepare(sql);
      },
    } as unknown as D1Database;
    const { status, body } = await call(form(), { DB: flaky, R2: fakeR2() });
    expect(status).toBe(500);
    expect(String(body.error)).toMatch(/not saved.*try again/i);
    const [a] = await attempts(db);
    expect(a).toMatchObject({ gate: 'internal', step: 'internal', attempt_id: body.attempt_id });
    expect(String(a.detail)).toMatch(/database overloaded[\s\S]*at /); // message + stack
  });

  it('logs a failed cleanup with the submission id, so orphan files can be found', async () => {
    const db = sqliteD1();
    db.raw.exec('DROP TABLE submission_tokens');
    const r2 = fakeR2({ failDelete: true });
    const { status } = await call(form(), { DB: db, R2: r2 });
    expect(status).toBe(500);
    const [a] = await attempts(db);
    expect(String(a.cleanup)).toMatch(/cleanup failed: R2 delete failed; orphan files: community\//);
    expect(a.submission_id).toEqual(expect.any(String));
    expect(String(a.cleanup)).toContain(String(a.submission_id));
  });

  it('treats a batch that committed before erroring as saved, and logs the warning', async () => {
    const db = sqliteD1();
    const flaky = {
      prepare: db.prepare.bind(db),
      batch: async (stmts: D1PreparedStatement[]) => { await db.batch(stmts); throw new Error('Network connection lost'); },
    } as unknown as D1Database;
    const r2 = fakeR2();
    const { status, body } = await call(form(), { DB: flaky, R2: r2 });
    expect(status).toBe(200);
    expect(r2.objects.size).toBe(1);
    const [a] = await attempts(db);
    expect(a).toMatchObject({ outcome: 'accepted', submission_id: body.id });
    expect(String(a.detail)).toMatch(/committed.*Network connection lost/);
  });

  it('never logs a fragment of the uploaded file when it cannot be parsed', async () => {
    const db = sqliteD1();
    const secret = 'PRIVATE-HOUSEHOLD-NAME';
    const bad = new File([`{"type":"FeatureCollection","features":[ ${secret}`], 'broken.geojson');
    const { status } = await call(form({}, bad), { DB: db, R2: fakeR2() });
    expect(status).toBe(400);
    const [a] = await attempts(db);
    expect(a.gate).toBe('parse');
    expect(String(a.detail)).toMatch(/^SyntaxError/);
    expect(String(a.detail)).not.toContain(secret);
  });

  it('refuses a description over 500 characters with a 400 and keeps nothing', async () => {
    const db = sqliteD1();
    const r2 = fakeR2();
    const r = await call(form({ description: 'd'.repeat(501) }), { DB: db, R2: r2 });
    expect(r.status).toBe(400);
    expect(r.body.error).toBe('description too long (max 500 chars)');
    expect(await count(db, 'submissions')).toBe(0);
    expect(r2.objects.size).toBe(0);
    expect((await attempts(db))[0]).toMatchObject({ outcome: 'rejected', gate: 'description' });
  });

  it('keeps the optional contact email for the maintainers, and only there', async () => {
    const db = sqliteD1();
    const r = await call(form({ contact_email: 'mapper@example.org' }), { DB: db, R2: fakeR2() });
    expect(r.status).toBe(200);
    expect(await db.prepare('SELECT contact_email FROM submissions').first()).toEqual({ contact_email: 'mapper@example.org' });
    expect(JSON.stringify(await attempts(db))).not.toContain('mapper@example.org');
  });

  it('stores no contact email when the field is left blank', async () => {
    const db = sqliteD1();
    expect((await call(form({ contact_email: '  ' }), { DB: db, R2: fakeR2() })).status).toBe(200);
    expect(await db.prepare('SELECT contact_email FROM submissions').first()).toEqual({ contact_email: null });
  });

  it('refuses a malformed contact email and keeps nothing', async () => {
    const db = sqliteD1();
    const r = await call(form({ contact_email: 'not an address' }), { DB: db, R2: fakeR2() });
    expect(r.status).toBe(400);
    expect(String(r.body.error)).toMatch(/contact_email/);
    expect(await count(db, 'submissions')).toBe(0);
    expect(JSON.stringify(await attempts(db))).not.toContain('not an address');
  });

  it('refuses a data year that is not a four-digit year from 1800 to next year', async () => {
    const next = new Date().getUTCFullYear() + 1;
    for (const y of ['20x9', '99', '1799', String(next + 1), '2019.5', '02019']) {
      const db = sqliteD1();
      const r = await call(form({ data_year: y }), { DB: db, R2: fakeR2() });
      expect(r.status, y).toBe(400);
      expect(String(r.body.error), y).toMatch(/data_year/);
      expect(await count(db, 'submissions')).toBe(0);
    }
    const db = sqliteD1();
    expect((await call(form({ data_year: String(next) }), { DB: db, R2: fakeR2() })).status).toBe(200);
    expect(await db.prepare('SELECT data_year FROM submissions').first()).toEqual({ data_year: next });
  });
});

describe('/api/submit: a file waiting for review has no address the sender could work out', () => {
  // The bucket is public, so whoever knows a key can open its file. A waiting or
  // rejected file stays private because its key is known to the database alone.
  it('stores it under a random folder, and the reply does not say which', async () => {
    const db = sqliteD1();
    const r2 = fakeR2();
    const { status, body } = await call(form(), { DB: db, R2: r2 });
    expect(status).toBe(200);
    const [key] = [...r2.objects.keys()];
    const secret = new RegExp(`^community/${body.id}/([\\w-]{22})/yavatmal_bus_stands\\.geojson$`).exec(key)?.[1];
    expect(secret).toBeTruthy();
    expect(JSON.stringify(body)).not.toContain(secret);
    expect(await db.prepare('SELECT r2_key FROM submissions').first()).toEqual({ r2_key: key });
  });
});

describe('/api/submit: a retried submission (client_key)', () => {
  // A submit whose reply is lost and is sent again must not make a second
  // pending submission, and must give the contributor a working admin token.
  const sha = async (s: string) =>
    [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s)))]
      .map((b) => b.toString(16).padStart(2, '0')).join('');
  const adminHashes = (db: D1Database, id: unknown) =>
    db.prepare("SELECT token_hash FROM submission_tokens WHERE submission_id = ? AND permission = 'admin'")
      .bind(id).all().then((r) => (r.results as { token_hash: string }[]).map((t) => t.token_hash));

  it('a retry with the same key answers with the same submission and a new working token', async () => {
    const db = sqliteD1();
    const r2 = fakeR2();
    const key = crypto.randomUUID();
    const first = await call(form({ client_key: key }), { DB: db, R2: r2 });
    const retry = await call(form({ client_key: key }), { DB: db, R2: r2 });
    expect([first.status, retry.status]).toEqual([200, 200]);
    expect(first.body.replayed).toBeUndefined();
    expect(retry.body).toMatchObject({ id: first.body.id, status: 'pending', replayed: true, expires_at: null });
    expect(retry.body.share_url).toBe(first.body.share_url);
    expect(retry.body.admin_token).not.toBe(first.body.admin_token);
    expect(retry.body.admin_url).toBe(`https://bharatlas.com/c/${first.body.id}#key=${retry.body.admin_token}`);
    expect(retry.body.report).toEqual(first.body.report);
    expect(await count(db, 'submissions')).toBe(1);
    expect(r2.objects.size).toBe(1);
    const hashes = await adminHashes(db, first.body.id);
    expect(hashes).toHaveLength(2);
    expect(hashes).toContain(await sha(String(retry.body.admin_token)));
    expect(hashes).toContain(await sha(String(first.body.admin_token)));
    const [, a] = await attempts(db);
    expect(a).toMatchObject({ outcome: 'replayed', gate: null, step: 'replay', submission_id: first.body.id, attempt_id: retry.body.attempt_id });
  });

  it('stores only the hash of the key, never the key', async () => {
    const db = sqliteD1();
    const key = crypto.randomUUID();
    await call(form({ client_key: key }), { DB: db, R2: fakeR2() });
    expect(await db.prepare('SELECT client_key_hash FROM submissions').first()).toEqual({ client_key_hash: await sha(key) });
    expect(JSON.stringify(await db.prepare('SELECT * FROM submissions').all())).not.toContain(key);
    expect(JSON.stringify(await attempts(db))).not.toContain(key);
  });

  it('different keys make different submissions', async () => {
    const db = sqliteD1();
    const a = await call(form({ client_key: crypto.randomUUID() }), { DB: db, R2: fakeR2() });
    const b = await call(form({ client_key: crypto.randomUUID() }), { DB: db, R2: fakeR2() });
    expect(a.body.id).not.toBe(b.body.id);
    expect(await count(db, 'submissions')).toBe(2);
  });

  it('no key still works, and two keyless sends are two submissions (as before)', async () => {
    const db = sqliteD1();
    const a = await call(form(), { DB: db, R2: fakeR2() });
    const b = await call(form(), { DB: db, R2: fakeR2() });
    expect([a.status, b.status]).toEqual([200, 200]);
    expect(await count(db, 'submissions')).toBe(2);
    expect(await db.prepare('SELECT client_key_hash FROM submissions').first()).toEqual({ client_key_hash: null });
  });

  it.each(['short', 'x'.repeat(65), 'has space in it 1234', 'semi;colon-0123456789', "quote'0123456789abcdef", 'ünïcode-0123456789'])(
    'a malformed key (%j) is a 400 before the file is read, and nothing is kept', async (key) => {
      const db = sqliteD1();
      const r2 = fakeR2();
      const { status, body } = await call(form({ client_key: key }), { DB: db, R2: r2 });
      expect(status).toBe(400);
      expect(body.error).toBe('client_key must be 16 to 64 letters, digits or dashes');
      expect(await count(db, 'submissions')).toBe(0);
      expect(r2.objects.size).toBe(0);
      const [a] = await attempts(db);
      expect(a).toMatchObject({ outcome: 'rejected', gate: 'fields' });
      expect(JSON.stringify(a)).not.toContain(key);
    });

  it('the same key with a different file is a 409 and keeps nothing new', async () => {
    const db = sqliteD1();
    const r2 = fakeR2();
    const key = crypto.randomUUID();
    await call(form({ client_key: key }), { DB: db, R2: r2 });
    const other = JSON.stringify({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [77.6, 12.9] }, properties: {} }] });
    const { status, body } = await call(form({ client_key: key }, new File([other], 'other.geojson')), { DB: db, R2: r2 });
    expect(status).toBe(409);
    expect(body.error).toMatch(/already sent with a different file/);
    expect(body.admin_token).toBeUndefined();
    expect(await count(db, 'submissions')).toBe(1);
    expect(await count(db, 'submission_tokens')).toBe(1);
    expect(r2.objects.size).toBe(1);
    expect((await attempts(db))[1]).toMatchObject({ outcome: 'rejected', gate: 'client_key' });
  });

  it('a key older than a day is not replayed (409): a leaked key cannot mint tokens forever', async () => {
    const db = sqliteD1();
    const key = crypto.randomUUID();
    await call(form({ client_key: key }), { DB: db, R2: fakeR2() });
    db.raw.exec("UPDATE submissions SET created_at = '2020-01-01T00:00:00.000Z'");
    const { status, body } = await call(form({ client_key: key }), { DB: db, R2: fakeR2() });
    expect(status).toBe(409);
    expect(body.error).toMatch(/more than a day ago/);
    expect(await count(db, 'submission_tokens')).toBe(1);
  });

  it('race: the second insert loses on the unique key, deletes its own file and answers as a replay', async () => {
    const db = sqliteD1();
    const r2 = fakeR2();
    const key = crypto.randomUUID();
    const winner = await call(form({ client_key: key }), { DB: db, R2: r2 });
    // The loser looked the key up before the winner committed: its first lookup sees nothing.
    let hidden = false;
    const late = {
      batch: db.batch.bind(db),
      prepare: (sql: string) => {
        if (!hidden && /client_key_hash = \?/.test(sql)) {
          hidden = true;
          return { bind: () => ({ first: async () => null }) };
        }
        return db.prepare(sql);
      },
    } as unknown as D1Database;
    const loser = await call(form({ client_key: key }), { DB: late, R2: r2 });
    expect(loser.status).toBe(200);
    expect(loser.body).toMatchObject({ id: winner.body.id, replayed: true });
    expect(await count(db, 'submissions')).toBe(1);
    expect([...r2.objects.keys()]).toEqual([expect.stringMatching(new RegExp(`^community/${winner.body.id}/[\\w-]{22}/yavatmal_bus_stands\\.geojson$`))]);
    expect(await adminHashes(db, winner.body.id)).toContain(await sha(String(loser.body.admin_token)));
    const [, a] = await attempts(db);
    expect(a).toMatchObject({ outcome: 'replayed', step: 'replay_race', cleanup: 'deleted 1 file(s)', submission_id: winner.body.id });
  });

  it('race: two sends at once with the same key make one submission', async () => {
    const db = sqliteD1();
    const r2 = fakeR2();
    const key = crypto.randomUUID();
    const [a, b] = await Promise.all([call(form({ client_key: key }), { DB: db, R2: r2 }), call(form({ client_key: key }), { DB: db, R2: r2 })]);
    expect([a.status, b.status]).toEqual([200, 200]);
    expect(a.body.id).toBe(b.body.id);
    expect(await count(db, 'submissions')).toBe(1);
    expect(r2.objects.size).toBe(1);
    expect(await count(db, 'submission_tokens')).toBe(2);
  });

  it('a replay whose new token cannot be written is a 500 and adds nothing', async () => {
    const db = sqliteD1();
    const key = crypto.randomUUID();
    await call(form({ client_key: key }), { DB: db, R2: fakeR2() });
    const noTokens = {
      batch: db.batch.bind(db),
      prepare: (sql: string) => {
        if (/INSERT INTO submission_tokens/.test(sql)) throw new Error('D1_ERROR: database overloaded');
        return db.prepare(sql);
      },
    } as unknown as D1Database;
    const { status, body } = await call(form({ client_key: key }), { DB: noTokens, R2: fakeR2() });
    expect(status).toBe(500);
    expect(body.admin_token).toBeUndefined();
    expect(await count(db, 'submissions')).toBe(1);
    expect(await count(db, 'submission_tokens')).toBe(1);
  });
});

describe('/api/submit: the body is checked by its declared length before it is read', () => {
  it('no content-length is a 411, logged, and nothing is kept', async () => {
    const db = sqliteD1();
    const r2 = fakeR2();
    const { status, body } = await call(form(), { DB: db, R2: r2 }, null);
    expect(status).toBe(411);
    expect(body.error).toBe('content-length required');
    expect(body.attempt_id).toMatch(/^att_/);
    expect(await count(db, 'submissions')).toBe(0);
    expect(r2.objects.size).toBe(0);
    expect((await attempts(db))[0]).toMatchObject({ outcome: 'rejected', gate: 'size', reason: 'content-length required' });
  });

  it.each(['abc', '-5', '1e9', ''])('a content-length that is not a whole number (%j) is a 400', async (len) => {
    const db = sqliteD1();
    const { status } = await call(form(), { DB: db, R2: fakeR2() }, len);
    expect(status).toBe(400);
    expect(await count(db, 'submissions')).toBe(0);
  });

  it('a declared length over the limit is a 413 before the body is read, and uses no rate allowance', async () => {
    const db = sqliteD1();
    const { status, body } = await call(form(), { DB: db, R2: fakeR2() }, String(27 * 1024 * 1024));
    expect(status).toBe(413);
    expect(body.limit_bytes).toBe(25 * 1024 * 1024);
    expect(await db.prepare('SELECT COUNT(*) n FROM rate_limits').first()).toEqual({ n: 0 });
  });
});

describe('/api/submit: fc_json is capped before it is parsed', () => {
  it('an fc_json over the cap is a 413, logged, and is never parsed', async () => {
    const db = sqliteD1();
    const fd = form({}, new File(['<kml/>'], 'stands.kml'));
    const parse = vi.spyOn(JSON, 'parse');
    fd.set('fc_json', new File(['{'.padEnd(MAX_FC_JSON_BYTES + 1, ' ')], 'fc.json'));
    const { status, body } = await call(fd, { DB: db, R2: fakeR2() });
    expect(status).toBe(413);
    expect(body.error).toBe('fc_json too large');
    expect(parse).not.toHaveBeenCalledWith(expect.stringMatching(/^\{ /));
    expect((await attempts(db))[0]).toMatchObject({ outcome: 'rejected', gate: 'size', reason: 'fc_json too large' });
    expect(await count(db, 'submissions')).toBe(0);
  });

  it('an fc_json sent as text is held to the same cap', async () => {
    const db = sqliteD1();
    const fd = form({}, new File(['<kml/>'], 'stands.kml'));
    fd.set('fc_json', '{'.padEnd(MAX_FC_JSON_BYTES + 1, ' '));
    const { status } = await call(fd, { DB: db, R2: fakeR2() });
    expect(status).toBe(413);
  });
});

describe('/api/submit: a fixable mistake does not use up the hourly allowance', () => {
  // 5 an hour is shared with layer requests and problem reports. A contributor
  // who gets a field wrong and fixes it must still be able to send.
  const rate = (db: D1Database) => db.prepare('SELECT hour_count, day_count FROM rate_limits').first();

  it('six refused sends (bad theme) and then a good one: the good one is saved', async () => {
    const db = sqliteD1();
    for (let i = 0; i < 6; i++) expect((await call(form({ category: 'nope' }), { DB: db, R2: fakeR2() })).status).toBe(400);
    expect(await rate(db)).toEqual({ hour_count: 0, day_count: 6 });
    expect((await call(form(), { DB: db, R2: fakeR2() })).status).toBe(200);
    expect(await rate(db)).toEqual({ hour_count: 1, day_count: 7 });
  });

  it.each([
    ['a parse failure', () => form({}, new File(['{not json'], 'x.geojson'))],
    ['a file that is not what its name says', () => { const fd = form({}, new File(['<OGRVRTDataSource/>'], 's.kml')); fd.set('fc_json', GEOJSON); return fd; }],
    ['a bad source URL', () => form({ source_url: 'not a url' })],
  ])('%s gives the allowance back', async (_n, make) => {
    const db = sqliteD1();
    expect((await call(make(), { DB: db, R2: fakeR2() })).status).toBe(400);
    expect(await rate(db)).toEqual({ hour_count: 0, day_count: 1 });
  });

  it('a duplicate of an accepted file (409) gives the allowance back', async () => {
    const db = sqliteD1();
    expect((await call(form(), { DB: db, R2: fakeR2() })).status).toBe(200);
    db.raw.exec("UPDATE submissions SET status = 'accepted', accepted_at = '2026-01-01T00:00:00.000Z'");
    expect((await call(form(), { DB: db, R2: fakeR2() })).status).toBe(409);
    expect(await rate(db)).toEqual({ hour_count: 1, day_count: 2 });
  });

  it('a save that fails on our side (500) gives the allowance back', async () => {
    const db = sqliteD1();
    expect((await call(form(), { DB: db, R2: fakeR2({ failPut: true }) })).status).toBe(500);
    expect(await rate(db)).toEqual({ hour_count: 0, day_count: 1 });
  });

  it('saved sends still count: the sixth in an hour is a 429', async () => {
    const db = sqliteD1();
    for (let i = 0; i < 5; i++) expect((await call(form(), { DB: db, R2: fakeR2() })).status).toBe(200);
    const sixth = await call(form(), { DB: db, R2: fakeR2() });
    expect(sixth.status).toBe(429);
    expect(await rate(db)).toEqual({ hour_count: 5, day_count: 5 });
  });

  it('a failed captcha uses no allowance and is checked first', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ success: false }))));
    const db = sqliteD1();
    expect((await call(form(), { DB: db, R2: fakeR2() })).status).toBe(400);
    expect(await rate(db)).toBeNull();
  });

  it('refused sends still count towards the day: the 21st send in a day is a 429', async () => {
    // Only the hour is given back, so a script sending bad files still stops at 20 a day.
    const db = sqliteD1();
    for (let i = 0; i < 20; i++) expect((await call(form({ category: 'nope' }), { DB: db, R2: fakeR2() })).status).toBe(400);
    expect((await call(form(), { DB: db, R2: fakeR2() })).status).toBe(429);
  });

  it('a refund never takes a count below zero', async () => {
    const db = sqliteD1();
    db.raw.exec("INSERT INTO rate_limits (ip_hash, hour_window_start, hour_count, day_window_start, day_count) VALUES ('x', '2026-01-01T00:00:00.000Z', 0, '2026-01-01T00:00:00.000Z', 0)");
    await refundRateLimit(db, 'x');
    expect(await db.prepare("SELECT hour_count, day_count FROM rate_limits WHERE ip_hash = 'x'").first()).toEqual({ hour_count: 0, day_count: 0 });
    db.raw.exec("UPDATE rate_limits SET hour_count = 3, day_count = 9 WHERE ip_hash = 'x'");
    await refundRateLimit(db, 'x');
    expect(await db.prepare("SELECT hour_count, day_count FROM rate_limits WHERE ip_hash = 'x'").first()).toEqual({ hour_count: 2, day_count: 9 });
  });
});
