import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { sqliteD1 } from './helpers/sqlite-d1';
import { onRequestPost, validateRequest } from '../functions/api/request-layer';

// POST /api/request-layer: a layer request is saved with a reference, or refused with nothing kept. The
// requester's email is stored for the owner's reply and never sent back; nothing is paid here.

const good = {
  what: 'Anganwadi centres in Pune with their ward', place: 'Pune', source: 'https://example.org/anganwadi',
  name: 'Asha R.', email: 'asha@example.org', q: 'anganwadi pune', turnstile_token: 'tok',
  use: 'Plan nutrition visits ward by ward',
};

async function call(body: unknown, db: D1Database, turnstileOk = true) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ success: turnstileOk }))));
  const request = new Request('https://bharatlas.com/api/request-layer', {
    method: 'POST', body: JSON.stringify(body), headers: { 'content-type': 'application/json', 'cf-connecting-ip': '203.0.113.9' },
  });
  const res = await onRequestPost({ request, env: { DB: db, TURNSTILE_SECRET: 's' }, waitUntil: () => {} } as never);
  return { status: res.status, body: (await res.json()) as Record<string, unknown> };
}
const rows = (db: D1Database) =>
  db.prepare('SELECT * FROM layer_requests').all().then((r) => r.results as Record<string, unknown>[]);

beforeEach(() => { vi.spyOn(console, 'error').mockImplementation(() => {}); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('/api/request-layer', () => {
  it('saves a request with a reference and status new, and never echoes the email', async () => {
    const db = sqliteD1();
    const { status, body } = await call(good, db);
    expect(status).toBe(201);
    expect(body.reference).toMatch(/^req_[A-Za-z0-9_-]{10}$/);
    expect(JSON.stringify(body)).not.toContain('asha@example.org');
    const [r] = await rows(db);
    expect(r).toMatchObject({ id: body.reference, kind: 'new', what: good.what, place: 'Pune', credit_name: 'Asha R.',
      email: 'asha@example.org', query: 'anganwadi pune', status: 'new', use_for: 'Plan nutrition visits ward by ward' });
    expect(body.message).toBe("Request received. We'll reply within 7 days to say whether we can build it. It's free.");
    expect(String(r.ip_hash)).not.toContain('203.0.113.9');
  });

  it('refuses a failed Turnstile check and keeps nothing', async () => {
    const db = sqliteD1();
    expect((await call(good, db, false)).status).toBe(403);
    expect(await rows(db)).toEqual([]);
  });

  it('refuses a request without what or a valid email, naming the field, and keeps nothing', async () => {
    const db = sqliteD1();
    const r1 = await call({ ...good, what: '' }, db);
    const r2 = await call({ ...good, email: 'not-an-email' }, db);
    expect([r1.status, r2.status]).toEqual([400, 400]);
    expect(r1.body.field).toBe('what');
    expect(r2.body.field).toBe('email');
    expect(await rows(db)).toEqual([]);
  });

  // Owner, 2026-12-17: what the layer is for is optional, and asked only of a new layer request.
  it('keeps what a new layer is for, optional and at most 1000 characters; support and grants have none', () => {
    const v = (b: Record<string, unknown>) => validateRequest(b);
    expect(v({ ...good, use: '' })).toMatchObject({ ok: true, value: { use_for: '' } });
    expect(v({ ...good, use: 'x'.repeat(1001) })).toMatchObject({ ok: false, field: 'use' });
    expect(v({ ...good, kind: 'support', layers: ['states'] })).toMatchObject({ ok: true, value: { use_for: '' } });
    expect(v({ ...good, kind: 'grant' })).toMatchObject({ ok: true, value: { use_for: '' } });
  });

  // Owner, 2026-12-09: the credit is required; "anonymous" is an answer, a blank is not.
  it('needs a credit, naming the field; "anonymous" is an answer, and a request may have no source', async () => {
    const db = sqliteD1();
    const blank = await call({ ...good, name: '  ' }, db);
    expect(blank.status).toBe(400);
    expect(blank.body.field).toBe('name');
    expect(await rows(db)).toEqual([]);
    expect((await call({ ...good, name: 'anonymous', source: '' }, db)).status).toBe(201);
    expect((await rows(db))[0]).toMatchObject({ credit_name: 'anonymous', source: '' });
  });

  it('needs a credit for support too', async () => {
    const db = sqliteD1();
    const r = await call({ ...good, kind: 'support', what: '', layers: ['lgd_states'], name: '' }, db);
    expect(r.status).toBe(400);
    expect(r.body.field).toBe('name');
  });
});

describe('validateRequest', () => {
  it('trims fields and caps their length', () => {
    const v = validateRequest({ ...good, what: '  x'.repeat(5) + 'roads  ', name: ' A ' });
    expect(v.ok && v.value.credit_name).toBe('A');
    const long = validateRequest({ ...good, what: 'x'.repeat(2001) });
    expect(long.ok).toBe(false);
  });
});

// Supporting layers goes through the same form (owner, 2026-12-04): each Rs 1,000 supports one layer for a
// year, so a supporter picks one or more layers and the reply asks for Rs 1,000 a layer.
describe('/api/request-layer, supporting layers', () => {
  const support = { kind: 'support', layers: ['wards_bengaluru', 'lgd_states'], name: 'Org A', email: 'team@example.org',
    turnstile_token: 'tok' };

  it('saves the layers, needing no description, and says what it will cost', async () => {
    const db = sqliteD1();
    const { status, body } = await call(support, db);
    expect(status).toBe(201);
    expect(body.message).toBe("Thanks. We'll reply within 7 days with the UPI details for Rs 2,000 (Rs 1,000 a layer " +
      'for a year). The credit goes up when it arrives.');
    expect((await rows(db))[0]).toMatchObject({ kind: 'support', support_layer: 'wards_bengaluru lgd_states', what: '',
      credit_name: 'Org A' });
  });

  it('counts a layer picked twice once', async () => {
    const db = sqliteD1();
    const { body } = await call({ ...support, layers: ['a_b', 'a_b'] }, db);
    expect(String(body.message)).toContain('Rs 1,000 (');
    expect((await rows(db))[0].support_layer).toBe('a_b');
  });

  it('refuses no layer, a malformed id or too many layers, naming the field, and keeps nothing', async () => {
    const db = sqliteD1();
    for (const layers of [[], ['wards; DROP TABLE'], Array.from({ length: 51 }, (_, i) => `l${i}`), 'not-a-list']) {
      const r = await call({ ...support, layers }, db);
      expect([r.status, r.body.field]).toEqual([400, 'layers']);
    }
    expect(await rows(db)).toEqual([]);
  });

  it('still takes the single layer an older page sends (support: id)', async () => {
    const db = sqliteD1();
    const { status } = await call({ support: 'wards_bengaluru', name: 'Org A', email: 'team@example.org', turnstile_token: 'tok' }, db);
    expect(status).toBe(201);
    expect((await rows(db))[0]).toMatchObject({ kind: 'support', support_layer: 'wards_bengaluru' });
  });
});

// A grant or partnership: an institution says what it would like to fund; the owner writes back.
describe('/api/request-layer, a grant or partnership', () => {
  const grant = { kind: 'grant', what: 'Ward layers for 10 cities, about a year', name: 'Example Foundation',
    email: 'grants@example.org', turnstile_token: 'tok' };

  it('saves it with the organisation and says we will write back', async () => {
    const db = sqliteD1();
    const { status, body } = await call(grant, db);
    expect(status).toBe(201);
    expect(body.message).toBe("Thanks. We'll write back within 7 days.");
    expect((await rows(db))[0]).toMatchObject({ kind: 'grant', what: grant.what, credit_name: 'Example Foundation', support_layer: '' });
  });

  it('needs what to fund and the organisation', async () => {
    const db = sqliteD1();
    expect((await call({ ...grant, what: '' }, db)).body.field).toBe('what');
    expect((await call({ ...grant, name: '' }, db)).body.field).toBe('name');
    expect(await rows(db)).toEqual([]);
  });

  it('refuses an unknown kind', async () => {
    const db = sqliteD1();
    expect((await call({ ...grant, kind: 'loan' }, db)).body.field).toBe('kind');
  });
});

// One JSON log line per outcome, so refusals show in the Worker logs; never the email or the free text.
describe('/api/request-layer logs each outcome', () => {
  // Outcomes go to console.log, a 500 to console.error (mocked in beforeEach).
  const lines = (spy: ReturnType<typeof vi.spyOn>) =>
    [...spy.mock.calls, ...vi.mocked(console.error).mock.calls]
      .flatMap((c) => { try { return [JSON.parse(String(c[0]))]; } catch { return []; } })
      .filter((l) => l.event === 'request_layer');

  it.each([
    ['saved', () => good, true, { outcome: 'saved', status: 201, kind: 'new' }],
    ['a failed check', () => good, false, { outcome: 'rejected', status: 403, reason: 'turnstile' }],
    ['a bad field', () => ({ ...good, email: 'not-an-email' }), true, { outcome: 'rejected', status: 400, reason: 'invalid', field: 'email' }],
  ])('%s', async (_n, body, ok, expected) => {
    const log = vi.spyOn(console, 'log').mockImplementation(() => {});
    await call(body(), sqliteD1(), ok as boolean);
    const got = lines(log);
    expect(got).toEqual([{ event: 'request_layer', ...expected }]);
    const raw = JSON.stringify(log.mock.calls);
    expect(raw).not.toContain('asha@example.org');
    expect(raw).not.toContain('Anganwadi');
  });

  it('not JSON, and over the rate limit', async () => {
    const log = vi.spyOn(console, 'log').mockImplementation(() => {});
    const db = sqliteD1();
    const request = new Request('https://bharatlas.com/api/request-layer', { method: 'POST', body: '{nope' });
    await onRequestPost({ request, env: { DB: db, TURNSTILE_SECRET: 's' }, waitUntil: () => {} } as never);
    for (let i = 0; i < 6; i++) await call(good, db);
    const got = lines(log);
    expect(got[0]).toEqual({ event: 'request_layer', outcome: 'rejected', status: 400, reason: 'not_json' });
    expect(got.at(-1)).toEqual({ event: 'request_layer', outcome: 'rejected', status: 429, reason: 'rate_limit' });
  });

  it('a failed save is logged with the database error, gives the rate allowance back, and keeps no personal data', async () => {
    const log = vi.spyOn(console, 'log').mockImplementation(() => {});
    const db = sqliteD1();
    db.raw.exec('DROP TABLE layer_requests');
    const r = await call(good, db);
    expect(r.status).toBe(500);
    expect(lines(log)).toEqual([{ event: 'request_layer', outcome: 'failed', status: 500, reason: 'insert', detail: expect.stringMatching(/layer_requests/) }]);
    expect(await db.prepare('SELECT hour_count FROM rate_limits').first()).toEqual({ hour_count: 0 });
    expect(JSON.stringify(log.mock.calls)).not.toContain('asha@example.org');
  });
});
