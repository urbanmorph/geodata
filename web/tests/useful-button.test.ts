// @vitest-environment happy-dom
// "Useful" everywhere (mobile audit P13, 2026-12-05): community cards on /layers and the /c/<id> page show the
// same Useful toggle as a layer's About panel: a bare "Useful" until the first vote, the count after. The
// endpoint stays /api/c/<id>/rate (votes live in layer_votes as c_<id>).
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { usefulButtonHtml, usefulCount } from '../../shared/useful.mjs';
import { renderViewPage } from '../functions/lib/render-view';
import type { SubmissionView } from '../functions/lib/submissions';

const C_VOTE = readFileSync(resolve(__dirname, '../public/c-vote.js'), 'utf8');
const runCVote = () => new Function(C_VOTE)();
const flush = () => new Promise((r) => setTimeout(r, 0));

describe('usefulButtonHtml', () => {
  it('is a bare "Useful" until the first vote, then the count', () => {
    expect(usefulCount(0)).toBe('');
    expect(usefulCount(3)).toBe('3');
    const zero = usefulButtonHtml('abc', 0);
    expect(zero).toBe('<button type="button" class="btn btn--line useful-toggle" data-vote-id="abc" aria-pressed="false">Useful <span class="useful-toggle__count"></span></button>');
    expect(usefulButtonHtml('abc', 12)).toContain('<span class="useful-toggle__count">12</span>');
  });

  it('escapes the id', () => {
    expect(usefulButtonHtml('"><x>', 0)).not.toContain('<x>');
  });
});

describe('/c/<id> page', () => {
  const sub = {
    id: 'rT0I6Kgo9X', created_at: '2026-05-20T10:00:00.000Z', updated_at: null, status: 'accepted',
    name: 'Bike lanes', description: 'Bike lanes', category: 'infrastructure', license: 'CC-BY-4.0',
    attribution: 'Someone', source_url: 'https://example.gov.in/data', is_original: 0, format: 'geojson',
    bytes: 1024, feature_count: 2, geometry_types: 'LineString', r2_key: 'community/rT0I6Kgo9X/f.geojson',
  } as SubmissionView;

  it('has the shared Useful button, no thumbs-up', () => {
    const html = renderViewPage({ submission: sub, ratingsCount: 0 });
    expect(html).toContain(usefulButtonHtml('rT0I6Kgo9X', 0));
    expect(html).not.toContain('👍');
    expect(renderViewPage({ submission: sub, ratingsCount: 42 })).toContain('<span class="useful-toggle__count">42</span>');
  });
});

describe('c-vote.js', () => {
  let sent: { url: string; method: string; body: unknown }[];
  let server: { up: number; myVote: 0 | 1 };
  beforeEach(() => {
    sent = [];
    server = { up: 2, myVote: 1 };
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const body = init?.body ? JSON.parse(String(init.body)) : null;
      sent.push({ url, method: init?.method || 'GET', body });
      if (body && body.vote !== server.myVote) server = { up: server.up + (body.vote ? 1 : -1), myVote: body.vote };
      return new Response(JSON.stringify({ up: server.up, down: 0, score: server.up, myVote: server.myVote }));
    }));
  });

  it('on a /c page, shows the live count and this person\'s vote, and toggles it', async () => {
    document.body.dataset.submissionId = 'abc';
    document.body.innerHTML = usefulButtonHtml('abc', 0);
    runCVote();
    await flush();
    const btn = document.querySelector('button')!;
    expect(btn.textContent).toBe('Useful 2');
    expect(btn.getAttribute('aria-pressed')).toBe('true');
    btn.click();
    await flush();
    expect(sent.at(-1)).toEqual({ url: '/api/c/abc/rate', method: 'POST', body: { vote: 0 } });
    expect(btn.getAttribute('aria-pressed')).toBe('false');
    expect(btn.textContent).toBe('Useful 1');
  });

  it('on /layers, asks nothing until a tap, then learns the vote and toggles it', async () => {
    delete document.body.dataset.submissionId;
    server = { up: 0, myVote: 0 };
    document.body.innerHTML = usefulButtonHtml('a1', 0) + usefulButtonHtml('b2', 5);
    runCVote();
    await flush();
    expect(sent).toEqual([]);
    const [a] = document.querySelectorAll('button');
    a.click();
    await flush();
    expect(sent.map((s) => [s.method, s.url, s.body])).toEqual([['GET', '/api/c/a1/rate', null], ['POST', '/api/c/a1/rate', { vote: 1 }]]);
    expect(a.textContent).toBe('Useful 1');
    expect(a.getAttribute('aria-pressed')).toBe('true');
  });
});
