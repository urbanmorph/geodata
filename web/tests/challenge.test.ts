// /challenge, the CoRE Stack and bharatlas challenge: its forms, what they save, and that nothing on the site
// links to it yet (owner, 2026-12-25: "let the page not be linked from anywhere on the site for now").
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { resolve } from 'node:path';
import { sqliteD1 } from './helpers/sqlite-d1';
import { onRequestPost } from '../functions/api/challenge';
import { check, NEEDS, AGREE } from '../../shared/challenge';
import { STATIC_PAGES as SITEMAP } from '../../shared/sitemap.mjs';
// @ts-expect-error: plain .mjs
import { problemPages, problemList, solutionList, layerTable, dataErrors } from '../scripts/challenge-page.mjs';

const web = resolve(__dirname, '..');
const read = (f: string) => readFileSync(resolve(web, f), 'utf8');
const KEY = '0123456789abcdef0123';
const problem = { kind: 'problem', client_key: KEY, need: '4', tell: 'Do farmers near our ponds grow a second crop?', place: 'Dewas',
  state: 'Madhya Pradesh', have: ['A survey or records'], name: 'Asha R.', org: 'Example CSO', contact: '98000 00000', ok: true, list: true, turnstile_token: 't' };
const solution = { kind: 'solution', client_key: KEY, problem: 'own', title: 'Ponds and crops', made: 'A dashboard', link: 'https://example.org/a',
  answer: 'Yes, in most villages.', for: 'Field staff', data: 'https://example.org/d.csv', used: ['bharatlas'], how: 'Soil and wells', asked: '',
  care: '', name: 'Ravi K.', contact: 'ravi@example.org', ...Object.fromEntries(AGREE.map(([k]) => [k, true])), turnstile_token: 't' };
const note = { kind: 'note', client_key: KEY, problem: 'ponds', about: 'working', tell: '', name: 'Mina', contact: 'mina@example.org', ok: true, turnstile_token: 't' };

async function call(body: unknown, db: D1Database, turnstileOk = true) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ success: turnstileOk }))));
  const request = new Request('https://bharatlas.com/api/challenge', { method: 'POST', body: typeof body === 'string' ? body : JSON.stringify(body),
    headers: { 'cf-connecting-ip': '203.0.113.9' } });
  const res = await onRequestPost({ request, env: { DB: db, TURNSTILE_SECRET: 's' }, waitUntil: () => {} } as never);
  return { status: res.status, body: (await res.json()) as Record<string, unknown> };
}
const rows = async (db: D1Database) => (await db.prepare('SELECT * FROM challenge_entries').all()).results as Record<string, unknown>[];
beforeEach(() => { vi.spyOn(console, 'error').mockImplementation(() => {}); vi.spyOn(console, 'log').mockImplementation(() => {}); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('what a form needs', () => {
  it('takes a full problem, solution and note', () => {
    for (const b of [problem, solution, note]) expect(check(b), b.kind).toMatchObject({ ok: true });
  });
  it.each([
    [problem, { need: '' }, 'need'], [problem, { need: '99' }, 'need'], [problem, { need: 'length' }, 'need'], [problem, { need: String(NEEDS.length - 1), tell: ' ' }, 'tell'],
    [problem, { place: '', state: '' }, 'place'], [problem, { state: 'Atlantis' }, 'state'], [problem, { have: [] }, 'have'],
    [problem, { have: ['x'] }, 'have'], [problem, { name: '' }, 'name'], [problem, { contact: 'call me' }, 'contact'],
    [problem, { contact: 'a@b' }, 'contact'], [problem, { ok: false }, 'ok'], [problem, { list: 'no' }, 'list'], [problem, { tell: 'x'.repeat(3001) }, 'tell'],
    [solution, { title: '' }, 'title'], [solution, { made: 'A song' }, 'made'], [solution, { link: 'javascript:alert(1)' }, 'link'],
    [solution, { answer: '' }, 'answer'], [solution, { for: '' }, 'for'], [solution, { data: 'my laptop' }, 'data'], [solution, { used: [] }, 'used'],
    [solution, { how: '' }, 'how'], [solution, { contact: '98000 00000' }, 'contact'], [solution, { problem: '<b>' }, 'problem'], [solution, { open: false }, 'open'],
    [solution, { safe: false }, 'safe'], [note, { about: 'question', tell: '' }, 'tell'], [note, { problem: 'own' }, 'problem'], [note, { ok: false }, 'ok'],
    [note, { client_key: 'short' }, 'client_key'], [note, { kind: 'other' }, 'kind'],
  ])('refuses %#, naming the field', (base, change, field) => {
    expect(check({ ...base, ...change })).toMatchObject({ ok: false, field });
  });
  it('takes a phone number or an email for a problem, and an empty problem text when a need is chosen', () => {
    for (const contact of ['+91 98000-00000', '080 2345 6789', 'a@b.org']) expect(check({ ...problem, contact }).ok, contact).toBe(true);
    expect(check({ ...problem, tell: '' }).ok).toBe(true);
  });
});

describe('POST /api/challenge', () => {
  it.each([[problem, 'prb_'], [solution, 'sol_'], [note, 'nte_']])('saves %# with a reference and never sends the contact back', async (b, prefix) => {
    const db = sqliteD1();
    const { status, body } = await call(b, db);
    expect(status).toBe(201);
    expect(String(body.reference).startsWith(prefix)).toBe(true);
    expect(JSON.stringify(body)).not.toContain(b.contact);
    const [r] = await rows(db);
    expect(r).toMatchObject({ id: body.reference, kind: b.kind, name: b.name, contact: b.contact, status: 'new' });
    const details = JSON.parse(String(r.details));
    expect(details).not.toHaveProperty('contact');
    expect(details).not.toHaveProperty('turnstile_token');
    expect(String(r.ip_hash)).not.toContain('203.0.113.9');
    expect(JSON.stringify(vi.mocked(console.log).mock.calls)).not.toContain(b.contact);
  });
  it('writes the need in words, so the list reads without the code', async () => {
    const db = sqliteD1();
    await call(problem, db);
    expect(JSON.parse(String((await rows(db))[0].details)).need).toBe(NEEDS[4][0]);
  });
  it('answers a second send of the same form with the first reference, one after the other or at once', async () => {
    const db = sqliteD1();
    const a = await call(problem, db);
    const b = await call(problem, db);
    expect(b.body.reference).toBe(a.body.reference);
    const db2 = sqliteD1();
    const both = await Promise.all([call(problem, db2), call(problem, db2)]);
    expect(both[0].body.reference).toBe(both[1].body.reference);
    expect(await rows(db2)).toHaveLength(1);
  });
  it('keeps nothing when the check fails, a field is wrong, or it is not JSON', async () => {
    const db = sqliteD1();
    expect((await call(problem, db, false)).status).toBe(403);
    const wrong = await call({ ...problem, name: '' }, db);
    expect([wrong.status, wrong.body.field]).toEqual([400, 'name']);
    for (const raw of ['{no', 'null', '3', '[]']) expect((await call(raw, db)).status, raw).toBe(400);
    expect(await rows(db)).toEqual([]);
  });
  it('stops after five sends in an hour, and gives the turn back when the save fails', async () => {
    const db = sqliteD1();
    const last = [];
    for (let i = 0; i < 6; i++) last.push((await call({ ...problem, client_key: KEY + i }, db)).status);
    expect(last).toEqual([201, 201, 201, 201, 201, 429]);
    const broken = sqliteD1();
    broken.raw.exec("CREATE TRIGGER t BEFORE INSERT ON challenge_entries BEGIN SELECT RAISE(ABORT, 'disk full'); END");
    expect((await call(problem, broken)).status).toBe(500);
    expect(await broken.prepare('SELECT hour_count FROM rate_limits').first()).toEqual({ hour_count: 0 });
  });
});

const P = { id: 'ponds', topic: 'Farming', state: 'Open', working: 2, title: 'Second crop <near> ponds?', place: 'One district', from: 'A CSO', has: 'A list',
  text: 'Text', good: 'Good', bharatlas: 'Soil', corestack: 'Crops', talk: [['Builder', 'Can you share?']] };
const S = { title: 'Ponds', by: 'Ravi', kind: 'A report', link: 'https://example.org', used: 'Soil', licence: 'CC BY 4.0', problem: 'ponds', on: 'CoRE Stack' };

describe('the problems and solutions on the page', () => {
  it('come from web/challenge.json, which is well formed', () => {
    expect(dataErrors(JSON.parse(read('challenge.json')))).toEqual([]);
  });
  it('names what is wrong in an entry', () => {
    expect(dataErrors({ problems: [P], solutions: [S] })).toEqual([]);
    const errs = dataErrors({ problems: [P, P, { ...P, id: 'Bad Id', state: 'Maybe', good: '' }], solutions: [{ ...S, link: 'javascript:x', problem: 'gone' }] }).join('\n');
    for (const w of ['used twice', 'Bad Id', 'state', 'good', 'link', 'gone']) expect(errs).toContain(w);
  });
  it('says so when there are none yet, and escapes what people wrote', () => {
    expect(problemList([])).toContain('No problems yet');
    expect(solutionList([], [])).toContain('No solutions yet');
    const html = problemPages([P]) + problemList([P]) + solutionList([S], [P]);
    expect(html).toContain('Second crop &lt;near&gt; ponds?');
    expect(html).toContain('data-page="problem/ponds"');
    expect(html).toContain('2 people are working on this.');
  });
});

describe('the page', () => {
  const html = read('challenge.html');
  const visible = html.replace(/<(style|script)[\s\S]*?<\/\1>/g, '').replace(/<[^>]+>/g, ' ');
  it('is built, with no gap left to fill in and no mock-up words', () => {
    expect(html).not.toMatch(/<!-- [A-Z_]+ -->/);
    expect(visible).not.toMatch(/mock-up|to be agreed|to confirm|undefined|Bharatlas/);
    expect(visible).not.toContain('—');
  });
  it('has a page or a part for every link inside it', () => {
    const pages = new Set([...html.matchAll(/data-page="([^"]+)"/g)].map((m) => m[1]));
    const ids = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]));
    const bad = [...html.matchAll(/href="#([^"]*)"/g)].map((m) => m[1]).filter((h) => h !== 'main' && !/^send\/[0-7]$/.test(h) && !pages.has(h) && !(pages.has(h.split('/')[0]) && ids.has(h.replace('/', '-'))));
    expect(bad).toEqual([]);
  });
  it('links only to layers we have', () => {
    const ids = new Set(JSON.parse(read('../catalog.json')).layers.map((l: { id: string }) => l.id));
    const used = [...html.matchAll(/href="\/view\/([^"]+)"/g)].map((m) => m[1]);
    expect(used.length).toBeGreaterThan(20);
    expect(used.filter((i) => !ids.has(i))).toEqual([]);
    expect(() => layerTable([['Water', ['not_a_layer']]], { layers: [] }, () => '')).toThrow(/not_a_layer/);
  });
});

describe('until the owner links it, nothing leads to /challenge', () => {
  it('tells search engines to leave it out, on the page and in the header', () => {
    expect(read('challenge.html')).toMatch(/<meta name="robots" content="noindex, nofollow"/);
    const block = read('public/_headers').split(/\n(?=\/)/).find((b) => b.startsWith('/challenge\n'));
    expect(block).toMatch(/X-Robots-Tag: noindex, nofollow/);
  });
  it('is not in the sitemap', () => {
    expect(SITEMAP.some((p: { loc: string }) => p.loc.includes('challenge'))).toBe(false);
    expect(read('public/sitemap.xml')).not.toContain('/challenge');
  });
  it('is not linked or named by any other page, the footer, llms.txt, robots.txt or the scripts', () => {
    const walk = (d: string): string[] => readdirSync(resolve(web, d)).flatMap((f) => (statSync(resolve(web, d, f)).isDirectory() ? walk(`${d}/${f}`) : [`${d}/${f}`]));
    const files = [...readdirSync(web).filter((f) => f.endsWith('.html') && !f.startsWith('challenge')), 'public/llms.txt', 'public/robots.txt',
      '../shared/footer.mjs', '../README.md', ...walk('src').filter((f) => f !== 'src/challenge.ts'), ...walk('functions').filter((f) => !/challenge|routes\.ts/.test(f))];
    expect(files.filter((f) => /["'/ (]\/?challenge(?=["'#?/) ])(?<!challenges)/.test(read(f)) && /\/challenge(?![s\w-])/.test(read(f)))).toEqual([]);
  });
});
