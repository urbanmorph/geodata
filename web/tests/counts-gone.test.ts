// /api/v1/layers/{id}/counts retired on 22 December 2026 (41 calls in its last 30 days): it answers 410 and
// names the /query call that does the same, and no page or description lists it.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { onRequestGet } from '../functions/api/v1/layers/[id]/counts';
import { openapiFor } from '../functions/lib/openapi';

const get = async (path: string, id: string) => {
  const r = await onRequestGet({ request: new Request(`https://bharatlas.com${path}`), params: { id } } as never);
  return { r, body: await r.json() as { error: string; status: number } };
};

describe('the retired counts endpoint', () => {
  it('answers 410 and points to /query, with the caller\'s own column and filter', async () => {
    const { r, body } = await get('/api/v1/layers/dist/counts?group_by=state&filter_col=zone&filter_val=A%20B', 'dist');
    expect(r.status).toBe(410);
    expect(body.status).toBe(410);
    expect(body.error).toContain('/api/v1/layers/dist/query?group_by=state&where=zone%3DA%20B');
    expect(r.headers.get('link')).toBe('</api/v1/layers/dist/query?group_by=state&where=zone%3DA%20B>; rel="successor-version"');
  });
  it('points to one row and the total when no column was asked for', async () => {
    const { body } = await get('/api/v1/layers/dist/counts', 'dist');
    expect(body.error).toContain('/api/v1/layers/dist/query?limit=1');
  });
  it('escapes the layer id', async () => {
    const { r } = await get('/api/v1/layers/x/counts', 'a>b"c');
    expect(r.headers.get('link')).toContain('/layers/a%3Eb%22c/query');
  });
  it('is in no page or description', () => {
    expect(Object.keys(openapiFor(true).paths)).not.toContain('/layers/{id}/counts');
    for (const f of ['public/llms.txt', 'docs.template.html', 'mcp.template.html']) {
      expect(readFileSync(resolve(__dirname, '..', f), 'utf8'), f).not.toMatch(/layers\/(:id|\{id\}|[a-z_]+)\/counts/);
    }
  });
});
