// "Came from the challenge page" (owner, 2026-12-30): the links on /challenge carry ?from=challenge, and the forms
// they lead to send it on, so a map request, an upload or a new collect map says where the person came from. Only a
// page we know is kept; anything else is dropped, never refused.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { sqliteD1 } from './helpers/sqlite-d1';
import { cameFrom, cameFromSearch, withCameFrom } from '../../shared/came-from';
import { onRequestPost as requestLayer } from '../functions/api/request-layer';
import { onRequestPost as submit } from '../functions/api/submit';
import { requestBody } from '../src/request-layer';

const web = resolve(__dirname, '..');
const read = (f: string) => readFileSync(resolve(web, f), 'utf8');

describe('the page someone came from', () => {
  it('is kept only when it is one we know', () => {
    expect(cameFrom('challenge')).toBe('challenge');
    for (const v of ['Challenge', 'someone@example.org', '', undefined, null, 7, ['challenge']]) expect(cameFrom(v)).toBeNull();
  });
  it('is read from the address', () => {
    expect(cameFromSearch('?from=challenge')).toBe('challenge');
    expect(cameFromSearch('?from=elsewhere')).toBeNull();
    expect(cameFromSearch('')).toBeNull();
  });
  it('goes on to the next page', () => {
    expect(withCameFrom('/preview', '?from=challenge')).toBe('/preview?from=challenge');
    expect(withCameFrom('/preview', '?from=elsewhere')).toBe('/preview');
    expect(withCameFrom('/preview', '?q=wells')).toBe('/preview');
  });
});

describe('the challenge page', () => {
  it('marks every link to a form', () => {
    const html = read('challenge.html');
    const main = html.slice(html.indexOf('<main'), html.indexOf('</main>'));
    const forms = [...main.matchAll(/href="((?:\/take-part|\/preview|https:\/\/collect\.bharatlas\.com)[^"]*)"/g)].map((m) => m[1]);
    expect(forms.sort()).toEqual([
      '/preview?from=challenge', '/preview?from=challenge', '/take-part?from=challenge#request', '/take-part?from=challenge#request',
      'https://collect.bharatlas.com/?from=challenge',
    ]);
  });
  it('the privacy page says it is kept', () => {
    expect(read('privacy.html')).toMatch(/challenge page/);
    expect(read('privacy.html')).toMatch(/whether you came from/);
  });
});

describe('saved with what is sent', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ success: true }))));
    vi.spyOn(console, 'log').mockImplementation(() => {});
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
  const ip = { 'cf-connecting-ip': '203.0.113.9' };
  const saved = async (db: D1Database, table: string) =>
    ((await db.prepare(`SELECT came_from FROM ${table}`).all()).results as { came_from: string | null }[]).map((r) => r.came_from);

  it('a map request, of any kind', async () => {
    const db = sqliteD1();
    const f = { what: 'Wells in Pune', place: '', source: '', use: '', name: 'anonymous', email: 'a@example.org' };
    for (const [kind, from] of [['new', 'challenge'], ['grant', 'challenge'], ['new', 'x@example.org'], ['new', undefined]] as const) {
      const request = new Request('https://bharatlas.com/api/request-layer', {
        method: 'POST', headers: { 'content-type': 'application/json', ...ip }, body: JSON.stringify({ ...requestBody(kind, f, [], '', 'tok'), came_from: from }),
      });
      expect((await requestLayer({ request, env: { DB: db, TURNSTILE_SECRET: 's' }, waitUntil: () => {} } as never)).status).toBe(201);
    }
    expect(await saved(db, 'layer_requests')).toEqual(['challenge', 'challenge', null, null]);
  });

  it('an upload', async () => {
    for (const [from, kept] of [['challenge', 'challenge'], ['x@example.org', null], ['', null]] as const) {
      const db = sqliteD1();
      const fd = new FormData();
      fd.set('file', new File([JSON.stringify({ type: 'FeatureCollection', features: [
        { type: 'Feature', geometry: { type: 'Point', coordinates: [78.13, 20.39] }, properties: { name: 'Well' } }] })], 'wells.geojson'));
      for (const [k, v] of Object.entries({ turnstile_token: 'tok', name: 'Wells', category: 'water', license: 'CC0-1.0',
        attribution: 'Field survey', source_url: 'https://example.org/wells', ...(from ? { came_from: from } : {}) })) fd.set(k, v);
      const draft = new Request('https://bharatlas.com/api/submit', { method: 'POST', body: fd });
      const bytes = await draft.arrayBuffer();
      const request = new Request(draft.url, { method: 'POST', body: bytes,
        headers: { ...ip, 'content-type': draft.headers.get('content-type')!, 'content-length': String(bytes.byteLength) } });
      const R2 = { put: async (key: string, b: ArrayBuffer) => ({ key, size: b.byteLength }), delete: async () => {} };
      const res = await submit({ request, env: { DB: db, R2, TURNSTILE_SECRET: 's' }, waitUntil: () => {} } as never);
      expect(res.status, JSON.stringify(await res.clone().json())).toBe(200);
      expect(JSON.stringify(await res.json())).not.toContain('came_from');
      expect(await saved(db, 'submissions')).toEqual([kept]);
    }
  });
});
