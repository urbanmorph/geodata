import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { sqliteD1 } from '../../collect/tests/functions/helpers/sqlite-d1';
import { onRequestGet, onRequestPost } from '../functions/api/c/[id]/rate';
import { onRequestGet as usefulCounts } from '../functions/api/c/useful-counts';

// /c/<id>'s "Useful" button (public/c-vote.js) keeps its endpoint and answer, but the votes live in
// layer_votes as c_<id> (migration 0024), so the community page and the layer's map count the same votes.

function db() {
  const d = sqliteD1();
  d.raw.exec(`INSERT INTO submissions (id, created_at, status, name, category, license, attribution, source_url, format, bytes, ip_hash, r2_key)
    VALUES ('commun0001', '2026-11-01', 'accepted', 'x', 'environment', 'CC0-1.0', 'Org A', 'https://x', 'geojson', 1, 'h', 'k')`);
  return d;
}
const ctx = (d: ReturnType<typeof db>, method: string, body?: unknown, ip = '203.0.113.9') => ({
  request: new Request('https://bharatlas.com/api/c/commun0001/rate', {
    method, headers: { 'cf-connecting-ip': ip, 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined,
  }),
  env: { DB: d }, params: { id: 'commun0001' }, waitUntil: () => {},
}) as never;

describe('/api/c/<id>/rate on layer_votes', () => {
  it('records, reads and takes back a vote, under the layer id c_<id>', async () => {
    const d = db();
    expect(await (await onRequestPost(ctx(d, 'POST', { vote: 1 }))).json()).toEqual({ up: 1, down: 0, score: 1, myVote: 1 });
    expect(await (await onRequestGet(ctx(d, 'GET', undefined, '198.51.100.7'))).json()).toEqual({ up: 1, down: 0, score: 1, myVote: 0 });
    expect((await d.prepare('SELECT layer_id FROM layer_votes').all()).results).toEqual([{ layer_id: 'c_commun0001' }]);
    expect(await (await onRequestPost(ctx(d, 'POST', { vote: 0 }))).json()).toEqual({ up: 0, down: 0, score: 0, myVote: 0 });
  });

  it('refuses a down vote, and an id that is not an accepted submission', async () => {
    const d = db();
    expect((await onRequestPost(ctx(d, 'POST', { vote: -1 }))).status).toBe(400);
    const other = { ...(ctx(d, 'GET') as object), params: { id: 'nothere001' } } as never;
    expect((await onRequestGet(other)).status).toBe(404);
  });

  it('is rate-limited like every useful vote', async () => {
    const d = db();
    for (let i = 0; i < 60; i++) await onRequestPost(ctx(d, 'POST', { vote: i % 2 }));
    expect((await onRequestPost(ctx(d, 'POST', { vote: 1 }))).status).toBe(429);
  });

  it('the home grid tally reads layer_votes, keyed by submission id', async () => {
    const d = db();
    await onRequestPost(ctx(d, 'POST', { vote: 1 }));
    await d.prepare("INSERT INTO layer_votes (layer_id, ip_hash, created_at) VALUES ('lgd_states', 'h', 'x')").run();
    const res = await usefulCounts({ request: new Request('https://bharatlas.com/api/c/useful-counts'), env: { DB: d }, waitUntil: () => {} } as never);
    expect(await res.json()).toEqual({ commun0001: 1 });
  });

  it('migration 0024 moves the useful votes from submission_ratings (down votes stay behind)', () => {
    const d = db();
    d.raw.exec(`INSERT INTO submission_ratings (submission_id, ip_hash, created_at, vote) VALUES ('commun0001', 'a', 't', 1), ('commun0001', 'b', 't', -1)`);
    const sql = readFileSync(resolve(__dirname, '../migrations/0024_layer_feedback.sql'), 'utf8');
    const copy = sql.slice(sql.indexOf('INSERT OR IGNORE INTO layer_votes'), sql.indexOf(';', sql.indexOf('INSERT OR IGNORE INTO layer_votes')) + 1);
    d.raw.exec(copy);
    d.raw.exec(copy); // twice changes nothing
    expect(d.raw.prepare('SELECT layer_id, ip_hash FROM layer_votes').all()).toEqual([{ layer_id: 'c_commun0001', ip_hash: 'a' }]);
  });
});

describe('one vote path for /api/c/<id>/rate and /api/layer-feedback (audit 2026-12-12)', () => {
  // The two endpoints made the same four calls by hand (stable IP hash, vote limit, write,
  // tally), so their limits could drift apart. castVote is that path, used by both.
  it('castVote records the vote under the stable IP hash and answers the fresh tally', async () => {
    const { castVote } = await import('../functions/lib/layer-feedback');
    const d = db();
    const req = new Request('https://bharatlas.com/x', { headers: { 'cf-connecting-ip': '203.0.113.9' } });
    expect(await castVote({ request: req, env: { DB: d } }, 'c_commun0001', 1, 'web')).toEqual({ useful: 1, myVote: 1, problems_open: 0 });
    expect(await castVote({ request: req, env: { DB: d } }, 'c_commun0001', 0, 'web')).toEqual({ useful: 0, myVote: 0, problems_open: 0 });
  });
  it('castVote answers null once the vote limit is used up, and writes nothing', async () => {
    const { castVote } = await import('../functions/lib/layer-feedback');
    const d = db();
    const req = new Request('https://bharatlas.com/x', { headers: { 'cf-connecting-ip': '203.0.113.9' } });
    for (let i = 0; i < 60; i++) await castVote({ request: req, env: { DB: d } }, 'c_commun0001', 0, 'web');
    expect(await castVote({ request: req, env: { DB: d } }, 'c_commun0001', 1, 'web')).toBeNull();
    expect((await d.prepare('SELECT COUNT(*) AS n FROM layer_votes').first())).toEqual({ n: 0 });
  });
  it('both endpoints vote through castVote', () => {
    for (const f of ['functions/api/c/[id]/rate.ts', 'functions/api/layer-feedback/[id].ts']) {
      const src = readFileSync(resolve(__dirname, '..', f), 'utf8');
      expect(src, f).toMatch(/castVote\(/);
      expect(src, f).not.toMatch(/recordLayerVote\(/);
    }
  });
});
