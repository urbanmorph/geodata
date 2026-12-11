import { describe, it, expect } from 'vitest';
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { filterCards, type LayerIndexEntry } from '../src/catalog-filter';
import { filterLayers } from '../functions/lib/catalog-api';

// The search contract every bake keeps. A layer carries search tags (the words
// people type that its title lacks); scripts/search_tags.json holds the ones a
// review added, and a re-bake that drops them fails here until
// `python3 scripts/apply_search_tags.py` puts them back. The expectations are
// real queries from the December 2026 review that must find their layer on the
// site (/layer-index.json, written by prerender before vitest runs) and, unless
// marked api: false, through the API and MCP.

const root = resolve(__dirname, '../..');
const catalog = JSON.parse(readFileSync(resolve(root, 'catalog.json'), 'utf8'));
const searchTags: Record<string, string[]> = JSON.parse(readFileSync(resolve(root, 'scripts/search_tags.json'), 'utf8'));
const expectations: { q: string; layer: string; api?: boolean }[] =
  JSON.parse(readFileSync(resolve(__dirname, 'fixtures/search-expectations.json'), 'utf8'));
const indexPath = resolve(__dirname, '../public/layer-index.json');

type Layer = { id: string; level: string; tags?: string[] };
const layers: Layer[] = catalog.layers;

describe('every layer can be searched for', () => {
  it('every layer carries search tags', () => {
    expect(layers.filter((l) => !l.tags?.length).map((l) => l.id)).toEqual([]);
  });
  it("keeps every tag in scripts/search_tags.json (run scripts/apply_search_tags.py after a bake)", () => {
    const lost = layers.flatMap((l) => (searchTags[l.id] || []).filter((t) => !l.tags?.includes(t)).map((t) => `${l.id}: ${t}`));
    expect(lost).toEqual([]);
  });
});

describe('real queries find their layer through the API and MCP', () => {
  const failing = expectations.filter((e) => e.api !== false)
    .filter((e) => !filterLayers(catalog.layers, { q: e.q }, catalog.level_meta).some((l) => l.id === e.layer));
  it(`${expectations.length} queries`, () => {
    expect(failing.map((e) => `${e.q} -> ${e.layer}`)).toEqual([]);
  });
});

describe.runIf(existsSync(indexPath))('real queries find their layer on the site', () => {
  const index: LayerIndexEntry[] = existsSync(indexPath) ? JSON.parse(readFileSync(indexPath, 'utf8')) : [];
  const cards = index.map((e) => ({ primary: e.p, body: e.b, layers: e.n }));
  const levelOf = new Map(layers.map((l) => [l.id, l.level]));
  // A layer that shares its level's row (an alternate source) is found through that row.
  const rowOf = (id: string) => {
    const own = index.findIndex((e) => e.i === id);
    return own >= 0 ? own : index.findIndex((e) => levelOf.get(e.i) === levelOf.get(id));
  };
  const visible = (q: string) => {
    const m = filterCards(cards, q).matches;
    return new Set(index.filter((_, i) => m[i]).map((e) => e.i));
  };

  it(`${expectations.length} queries`, () => {
    const failing = expectations.filter((e) => {
      const row = rowOf(e.layer);
      return row >= 0 && !visible(e.q).has(index[row].i);
    });
    expect(failing.map((e) => `${e.q} -> ${e.layer}`)).toEqual([]);
  });

  it('court words find the court layers only, and "my ward" is not Mysuru alone', () => {
    expect([...visible('court')].sort()).toEqual(['high_courts', 'nclt_benches', 'ngt_zones']);
    expect(visible('my ward').size).toBeGreaterThan(30);
    expect(visible('economy').has('bm_eco_zones')).toBe(false);
  });
});
