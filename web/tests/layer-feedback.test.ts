import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { sqliteD1 } from './helpers/sqlite-d1';
import { onRequestGet, onRequestPost } from '../functions/api/layer-feedback/[id]';
import { validateProblem } from '../functions/lib/layer-feedback';
import { __resetCatalogForTest } from '../functions/lib/catalog-loader';

// "Useful" and "Report a problem" on every layer (owner, 2026-12-05). Users judge the layers: one useful vote
// per person per layer (reversible), and problem reports that land in the ops queue with the other messages.

const CATALOG = { categories: {}, levels: {}, level_meta: {}, layers: [{ id: 'lgd_villages', name: 'Villages' }, { id: 'c_baked00001' }] };
const assets = { fetch: async (u: string) => (String(u).endsWith('/catalog.json') ? new Response(JSON.stringify(CATALOG)) : new Response('')) };

type Db = ReturnType<typeof sqliteD1>;
function env(db: Db, extra = {}) { return { DB: db, ASSETS: assets, TURNSTILE_SECRET: 's', ...extra }; }

async function get(db: Db, id: string, ip = '203.0.113.9') {
  const request = new Request(`https://bharatlas.com/api/layer-feedback/${id}`, { headers: { 'cf-connecting-ip': ip } });
  const res = await onRequestGet({ request, env: env(db), params: { id }, waitUntil: () => {} } as never);
  return { status: res.status, headers: res.headers, body: (await res.json()) as Record<string, unknown> };
}
async function post(db: Db, id: string, body: unknown, { ip = '203.0.113.9', turnstileOk = true } = {}) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ success: turnstileOk }))));
  const request = new Request(`https://bharatlas.com/api/layer-feedback/${id}`, {
    method: 'POST', body: JSON.stringify(body), headers: { 'content-type': 'application/json', 'cf-connecting-ip': ip },
  });
  const res = await onRequestPost({ request, env: env(db), params: { id }, waitUntil: () => {} } as never);
  return { status: res.status, body: (await res.json()) as Record<string, unknown> };
}
const problems = (db: Db) =>
  db.prepare("SELECT * FROM layer_requests WHERE kind = 'problem'").all().then((r) => r.results as Record<string, unknown>[]);

beforeEach(() => { __resetCatalogForTest(); vi.spyOn(console, 'error').mockImplementation(() => {}); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('GET /api/layer-feedback/<layer>', () => {
  it('says how many found it useful, whether this person did, and how many problems are open', async () => {
    const db = sqliteD1();
    expect((await get(db, 'lgd_villages')).body).toEqual({ useful: 0, myVote: 0, problems_open: 0 });
    await post(db, 'lgd_villages', { kind: 'useful', vote: 1 });
    await post(db, 'lgd_villages', { kind: 'useful', vote: 1 }, { ip: '198.51.100.7' });
    await post(db, 'lgd_villages', { kind: 'problem', what: 'Ward 59 is drawn wrong', turnstile_token: 't' });
    const mine = await get(db, 'lgd_villages');
    expect(mine.body).toEqual({ useful: 2, myVote: 1, problems_open: 1 });
    expect((await get(db, 'lgd_villages', '192.0.2.1')).body).toEqual({ useful: 2, myVote: 0, problems_open: 1 });
    // myVote is this person's: never kept by a shared cache
    expect(mine.headers.get('cache-control')).toMatch(/private/);
  });

  it('counts only open problems: one the owner answered is no longer "being looked at"', async () => {
    const db = sqliteD1();
    await post(db, 'lgd_villages', { kind: 'problem', what: 'a', turnstile_token: 't' });
    await post(db, 'lgd_villages', { kind: 'problem', what: 'b', turnstile_token: 't' });
    await db.prepare("UPDATE layer_requests SET status = 'answered' WHERE what = 'a'").run();
    expect((await get(db, 'lgd_villages')).body.problems_open).toBe(1);
  });

  it('answers 404 for a layer that does not exist, and for a community id that is not accepted', async () => {
    const db = sqliteD1();
    expect((await get(db, 'no_such_layer')).status).toBe(404);
    expect((await get(db, 'c_notthere01')).status).toBe(404);
    expect((await get(db, '../etc')).status).toBe(404);
  });

  it('knows an accepted community layer, baked or not, by c_<submission id>', async () => {
    const db = sqliteD1();
    db.raw.exec(`INSERT INTO submissions (id, created_at, status, name, category, license, attribution, source_url, format, bytes, ip_hash, r2_key)
      VALUES ('unbaked0001', '2026-11-01', 'accepted', 'x', 'environment', 'CC0-1.0', 'Org A', 'https://x', 'geojson', 1, 'h', 'k'),
             ('pending0001', '2026-11-01', 'pending', 'x', 'environment', 'CC0-1.0', 'Org A', 'https://x', 'geojson', 1, 'h', 'k')`);
    expect((await get(db, 'c_unbaked0001')).status).toBe(200);
    expect((await get(db, 'c_baked00001')).status).toBe(200);
    expect((await get(db, 'c_pending0001')).status).toBe(404);
  });
});

describe('POST a useful vote', () => {
  it('records one vote per person per layer, and takes it back with vote 0', async () => {
    const db = sqliteD1();
    expect((await post(db, 'lgd_villages', { kind: 'useful', vote: 1 })).body).toEqual({ useful: 1, myVote: 1, problems_open: 0 });
    expect((await post(db, 'lgd_villages', { kind: 'useful', vote: 1 })).body).toMatchObject({ useful: 1 });
    expect((await post(db, 'lgd_villages', { kind: 'useful', vote: 0 })).body).toEqual({ useful: 0, myVote: 0, problems_open: 0 });
    const rows = (await db.prepare('SELECT * FROM layer_votes').all()).results;
    expect(rows).toEqual([]);
  });

  it('keeps no address, only a hash, and needs no Turnstile', async () => {
    const db = sqliteD1();
    expect((await post(db, 'lgd_villages', { kind: 'useful', vote: 1 }, { turnstileOk: false })).status).toBe(200);
    const [row] = (await db.prepare('SELECT * FROM layer_votes').all()).results as Record<string, unknown>[];
    expect(row).toMatchObject({ layer_id: 'lgd_villages', channel: 'web' });
    expect(String(row.ip_hash)).not.toContain('203.0.113.9');
  });

  it('refuses a vote that is not 1 or 0', async () => {
    const db = sqliteD1();
    expect((await post(db, 'lgd_villages', { kind: 'useful', vote: -1 })).status).toBe(400);
    expect((await post(db, 'lgd_villages', { kind: 'nope' })).status).toBe(400);
  });

  it('is rate-limited per person: 60 votes an hour', async () => {
    const db = sqliteD1();
    for (let i = 0; i < 60; i++) await post(db, 'lgd_villages', { kind: 'useful', vote: i % 2 });
    const r = await post(db, 'lgd_villages', { kind: 'useful', vote: 1 });
    expect(r.status).toBe(429);
    // another person is not held back
    expect((await post(db, 'lgd_villages', { kind: 'useful', vote: 1 }, { ip: '198.51.100.7' })).status).toBe(200);
  });
});

describe('POST a problem report', () => {
  const report = { kind: 'problem', what: 'Ward 59 boundary cuts through the old city', lat: 25.61, lng: 85.14,
    email: 'person@example.org', turnstile_token: 't' };

  it('saves it as a layer_requests row of kind problem, with the layer, the pin and the email, and never echoes the email', async () => {
    const db = sqliteD1();
    const { status, body } = await post(db, 'lgd_villages', report);
    expect(status).toBe(201);
    expect(body.reference).toMatch(/^req_[A-Za-z0-9_-]{10}$/);
    expect(body.message).toBe("Thanks. We'll look at it. If you left an email, we'll tell you what we find.");
    expect(JSON.stringify(body)).not.toContain('person@example.org');
    const [r] = await problems(db);
    expect(r).toMatchObject({ id: body.reference, kind: 'problem', layer_id: 'lgd_villages', what: report.what, lat: 25.61, lng: 85.14,
      email: 'person@example.org', status: 'new', channel: 'web' });
  });

  it('needs no email and no pin', async () => {
    const db = sqliteD1();
    expect((await post(db, 'lgd_villages', { kind: 'problem', what: 'Out of date', turnstile_token: 't' })).status).toBe(201);
    expect((await problems(db))[0]).toMatchObject({ email: '', lat: null, lng: null });
  });

  it('refuses a failed Turnstile check on the web form, and keeps nothing', async () => {
    const db = sqliteD1();
    expect((await post(db, 'lgd_villages', report, { turnstileOk: false })).status).toBe(403);
    expect(await problems(db)).toEqual([]);
  });

  it('refuses a report on a layer that does not exist', async () => {
    const db = sqliteD1();
    expect((await post(db, 'no_such_layer', report)).status).toBe(404);
    expect(await problems(db)).toEqual([]);
  });

  it('is rate-limited like the other forms (5 an hour from one place)', async () => {
    const db = sqliteD1();
    for (let i = 0; i < 5; i++) expect((await post(db, 'lgd_villages', report)).status).toBe(201);
    expect((await post(db, 'lgd_villages', report)).status).toBe(429);
  });
});

// The MCP tool layer_feedback (at the user's word only): no Turnstile (an assistant cannot solve one), so a
// tighter limit of its own, and every row says it came through the MCP.
describe('POST through the MCP (channel mcp)', () => {
  it('saves a problem without Turnstile, marked mcp', async () => {
    const db = sqliteD1();
    const r = await post(db, 'lgd_villages', { channel: 'mcp', kind: 'problem', what: 'The user says ward 12 is missing' }, { turnstileOk: false });
    expect(r.status).toBe(201);
    expect((await problems(db))[0]).toMatchObject({ channel: 'mcp', email: '', what: 'The user says ward 12 is missing' });
  });

  it('records a useful vote marked mcp', async () => {
    const db = sqliteD1();
    expect((await post(db, 'lgd_villages', { channel: 'mcp', kind: 'useful', vote: 1 })).body).toMatchObject({ useful: 1 });
    expect((await db.prepare('SELECT channel FROM layer_votes').all()).results).toEqual([{ channel: 'mcp' }]);
  });

  it('takes no email (an assistant must not pass one on)', async () => {
    const db = sqliteD1();
    await post(db, 'lgd_villages', { channel: 'mcp', kind: 'problem', what: 'x', email: 'person@example.org' });
    expect((await problems(db))[0].email).toBe('');
  });

  it('allows 10 an hour from one client, votes and problems together', async () => {
    const db = sqliteD1();
    for (let i = 0; i < 10; i++) {
      const s = (await post(db, 'lgd_villages', i % 2 ? { channel: 'mcp', kind: 'useful', vote: 1 } : { channel: 'mcp', kind: 'problem', what: `n${i}` })).status;
      expect(s).toBeLessThan(300);
    }
    expect((await post(db, 'lgd_villages', { channel: 'mcp', kind: 'useful', vote: 1 })).status).toBe(429);
  });
});

describe('validateProblem', () => {
  it('needs what, at most 2000 characters, trimmed', () => {
    expect(validateProblem({ what: '  ' })).toMatchObject({ ok: false, field: 'what' });
    expect(validateProblem({ what: 'x'.repeat(2001) })).toMatchObject({ ok: false, field: 'what' });
    expect(validateProblem({ what: ' Wrong name ' })).toEqual({ ok: true, value: { what: 'Wrong name', email: '', lat: null, lng: null } });
  });

  it('takes a pin only as both a latitude and a longitude, on the globe', () => {
    expect(validateProblem({ what: 'x', lat: 12.9 })).toMatchObject({ ok: false, field: 'lat' });
    expect(validateProblem({ what: 'x', lat: 95, lng: 77 })).toMatchObject({ ok: false, field: 'lat' });
    expect(validateProblem({ what: 'x', lat: '12.9', lng: 77 })).toMatchObject({ ok: false, field: 'lat' });
    expect(validateProblem({ what: 'x', lat: null, lng: null })).toMatchObject({ ok: true });
    expect(validateProblem({ what: 'x', lat: 12.97161, lng: 77.59461 })).toMatchObject({ ok: true, value: { lat: 12.97161, lng: 77.59461 } });
  });

  it('checks an email only when one is given', () => {
    expect(validateProblem({ what: 'x', email: 'nope' })).toMatchObject({ ok: false, field: 'email' });
    expect(validateProblem({ what: 'x', email: ' a@example.org ' })).toMatchObject({ ok: true, value: { email: 'a@example.org' } });
  });
});

describe('POST /api/layer-feedback logs each problem report outcome', () => {
  // Outcomes go to console.log, a 500 to console.error (mocked in beforeEach).
  const lines = (spy: ReturnType<typeof vi.spyOn>) =>
    [...spy.mock.calls, ...vi.mocked(console.error).mock.calls]
      .flatMap((c) => { try { return [JSON.parse(String(c[0]))]; } catch { return []; } })
      .filter((l) => l.event === 'layer_feedback');
  const report = { kind: 'problem', what: 'Ward 59 is drawn wrong', email: 'me@example.org', turnstile_token: 't' };

  it('saved, refused by the check, a bad field, an unknown layer: one line each, no email or text', async () => {
    const log = vi.spyOn(console, 'log').mockImplementation(() => {});
    const db = sqliteD1();
    await post(db, 'lgd_villages', report);
    await post(db, 'lgd_villages', report, { turnstileOk: false });
    await post(db, 'lgd_villages', { ...report, what: '' });
    await post(db, 'no_such_layer', report);
    expect(lines(log)).toEqual([
      { event: 'layer_feedback', kind: 'problem', channel: 'web', outcome: 'saved', status: 201 },
      { event: 'layer_feedback', kind: 'problem', channel: 'web', outcome: 'rejected', status: 403, reason: 'turnstile' },
      { event: 'layer_feedback', kind: 'problem', channel: 'web', outcome: 'rejected', status: 400, reason: 'invalid', field: 'what' },
      { event: 'layer_feedback', kind: 'problem', channel: 'web', outcome: 'rejected', status: 404, reason: 'no_layer' },
    ]);
    const raw = JSON.stringify(log.mock.calls);
    expect(raw).not.toContain('me@example.org');
    expect(raw).not.toContain('Ward 59');
  });

  it('over the rate limit is a logged 429', async () => {
    const log = vi.spyOn(console, 'log').mockImplementation(() => {});
    const db = sqliteD1();
    for (let i = 0; i < 6; i++) await post(db, 'lgd_villages', report);
    expect(lines(log).at(-1)).toEqual({ event: 'layer_feedback', kind: 'problem', channel: 'web', outcome: 'rejected', status: 429, reason: 'rate_limit' });
  });

  it('a failed save is logged, and gives the rate allowance back', async () => {
    const log = vi.spyOn(console, 'log').mockImplementation(() => {});
    const db = sqliteD1();
    db.raw.exec('DROP TABLE layer_requests');
    expect((await post(db, 'lgd_villages', report)).status).toBe(500);
    expect(lines(log)).toEqual([{ event: 'layer_feedback', kind: 'problem', channel: 'web', outcome: 'failed', status: 500, reason: 'insert', detail: expect.any(String) }]);
    expect(await db.prepare('SELECT hour_count FROM rate_limits').first()).toEqual({ hour_count: 0 });
  });

  it('a request that is not JSON or has no kind is a logged 400', async () => {
    const log = vi.spyOn(console, 'log').mockImplementation(() => {});
    await post(sqliteD1(), 'lgd_villages', { kind: 'other' });
    expect(lines(log)).toEqual([{ event: 'layer_feedback', channel: 'web', outcome: 'rejected', status: 400, reason: 'kind' }]);
  });
});
