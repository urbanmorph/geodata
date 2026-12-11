import { describe, it, expect } from 'vitest';
import { onRequestGet } from '../functions/api/v1/usage';

// A failed api_usage read was answered as a cached 200 with zero API calls (a leftover from before
// migration 0017; audit 12 Dec 2026). It now fails like the download read: 503, not cached zeros.
function db(apiFails: boolean) {
  return {
    prepare: (sql: string) => ({
      bind: () => ({
        all: async () => {
          if (sql.includes('api_usage') && apiFails) throw new Error('D1_ERROR: no such table: api_usage');
          return { results: sql.includes('download_counts') ? [{ layer_id: 'lgd_states', count: 5 }] : [{ layer_id: 'lgd_states', channel: 'mcp', count: 2 }] };
        },
      }),
    }),
  };
}
const get = (fails: boolean) => (onRequestGet as unknown as (c: unknown) => Promise<Response>)({
  request: new Request('https://bharatlas.com/api/v1/usage'),
  env: { DB: db(fails) },
  waitUntil: () => {},
  params: {},
});

describe('GET /api/v1/usage', () => {
  it('answers downloads and API use', async () => {
    const res = await get(false);
    expect(res.status).toBe(200);
    expect(JSON.stringify(await res.json())).toContain('"mcp":2');
  });
  it('a failed API-use read is an error, not zeros', async () => {
    const res = await get(true);
    expect(res.status).toBe(503);
  });
});
