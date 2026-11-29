// A browser may hold a day-old /catalog.json (stale-while-revalidate), so a layer
// published since is missing from it and /view/<id> said "unknown layer" with a
// blank map (seen on transit_stops, 28 Nov 2026). catalogHolding asks once more,
// past the browser cache, before giving up, and the fresh copy serves every caller.
import { describe, it, expect, vi, beforeEach } from 'vitest';

const OLD = { layers: [{ id: 'old' }] };
const NEW = { layers: [{ id: 'old' }, { id: 'new' }] };

let calls: Array<RequestInit | undefined>;
beforeEach(() => {
  vi.resetModules();
  calls = [];
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init?: RequestInit) => {
    calls.push(init);
    return new Response(JSON.stringify(init?.cache === 'no-cache' ? NEW : OLD));
  }));
});

describe('catalogHolding', () => {
  it('uses the catalog already loaded when it has the layer, with no second fetch', async () => {
    const { catalogHolding } = await import('../src/catalog');
    expect((await catalogHolding('old')).layers?.map((l) => l.id)).toEqual(['old']);
    expect(calls).toHaveLength(1);
  });

  it('fetches past the browser cache once when the layer is missing, and every caller then gets that copy', async () => {
    const { catalogHolding, getCatalog } = await import('../src/catalog');
    const cat = await catalogHolding('new');
    expect(cat.layers?.some((l) => l.id === 'new')).toBe(true);
    expect(calls.map((c) => c?.cache)).toEqual([undefined, 'no-cache']);
    expect((await getCatalog()).layers?.some((l) => l.id === 'new')).toBe(true);
    expect(calls).toHaveLength(2);
  });

  it('a layer missing from the fresh copy too stays missing, after one retry', async () => {
    const { catalogHolding } = await import('../src/catalog');
    expect((await catalogHolding('nope')).layers?.some((l) => l.id === 'nope')).toBe(false);
    expect(calls).toHaveLength(2);
  });
});
