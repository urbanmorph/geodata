// Every map page has a search box: each layer has a line in scripts/layer_search.json (which columns name a place,
// or why none does), and a name index baked from the parquet the catalog names now. A new or refreshed layer fails
// here until `python3 -u scripts/bake_name_index.py bake`, then `upload`, has run.
import { describe, it, expect } from 'vitest';
import { existsSync, readFileSync, readdirSync } from 'node:fs';

const ROOT = new URL('../../', import.meta.url);
const json = <T>(p: string): T => JSON.parse(readFileSync(new URL(p, ROOT), 'utf8')) as T;
type Spec = { none?: string; name?: string | string[] };
const layers = json<{ layers: { id: string; parquet?: { url: string; bytes: number | null } }[] }>('catalog.json').layers;
const specs = json<Record<string, Spec>>('scripts/layer_search.json');
const DIR = 'web/public/api-data/name-index/';

describe('the search box has names to search on every layer', () => {
  it('each layer has a line in scripts/layer_search.json, and each line a layer', () => {
    expect(layers.filter((l) => !specs[l.id]).map((l) => l.id), 'add a line saying what names a place').toEqual([]);
    const ids = new Set(layers.map((l) => l.id));
    expect(Object.keys(specs).filter((id) => !ids.has(id)), 'no such layer').toEqual([]);
  });
  it('a layer with no search says why', () => {
    for (const [id, s] of Object.entries(specs)) if ('none' in s) expect(s.none!.length, id).toBeGreaterThan(20);
  });
  it('each index is baked from the parquet the catalog names, with the same columns', () => {
    const stale = layers.filter((l) => specs[l.id]?.name && l.parquet?.url).filter((l) => {
      const p = `${DIR}${l.id}.json`;
      if (!existsSync(new URL(p, ROOT))) return true;
      const m = json<{ parquet: { url: string; bytes: number | null }; search: Spec; places: number }>(p);
      return m.parquet.url !== l.parquet!.url || m.parquet.bytes !== (l.parquet!.bytes ?? null)
        || JSON.stringify(m.search) !== JSON.stringify(specs[l.id]) || m.places < 1;
    }).map((l) => l.id);
    expect(stale, 'run python3 -u scripts/bake_name_index.py bake, then upload').toEqual([]);
  });
  it('no index is left for a layer that has none', () => {
    const files = readdirSync(new URL(DIR, ROOT)).map((f) => f.replace(/\.json$/, ''));
    expect(files.filter((id) => !specs[id]?.name)).toEqual([]);
  });
});
