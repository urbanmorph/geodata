// The place files the searches use are made from the layers the catalog names now (scripts/bake_place_index.py). A
// refreshed source layer, or a layer whose tiles changed, fails here until `bake`, then `upload`, has run.
import { describe, it, expect } from 'vitest';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';

const ROOT = new URL('../../', import.meta.url);
const text = (p: string) => readFileSync(new URL(p, ROOT));
const json = (p: string) => JSON.parse(text(p).toString('utf8'));
const layers: { id: string; parquet?: { url: string; bytes: number | null }; pmtiles?: { url: string } }[] = json('catalog.json').layers;
const index = json('web/public/api-data/place-index.json');
const HOW = 'run python3 -u scripts/bake_place_index.py bake, then upload';

describe('the place index', () => {
  it('is baked from the layers and towns there are now', () => {
    for (const [id, src] of Object.entries<{ url?: string; bytes?: number; md5?: string }>(index.sources)) {
      if (id === 'towns') {
        expect(src.md5, HOW).toBe(createHash('md5').update(text('shared/town_index.json')).digest('hex'));
        continue;
      }
      const l = layers.find((x) => x.id === id);
      expect(src.url, `${id}: ${HOW}`).toBe(l?.parquet?.url);
      expect(src.bytes, `${id}: ${HOW}`).toBe(l?.parquet?.bytes ?? null);
    }
  });
  it('reads the same columns as each layer\'s own search', () => {
    const specs = json('scripts/layer_search.json');
    for (const [id, s] of Object.entries(index.search)) expect(s, `${id}: ${HOW}`).toEqual(specs[id]);
  });
  it('knows the extent of every layer with tiles', () => {
    const { tiles, extents } = json('web/public/api-data/layer-extents.json');
    const now = Object.fromEntries(layers.filter((l) => l.pmtiles?.url).map((l) => [l.id, l.pmtiles!.url.split('/').pop()]));
    expect(tiles, HOW).toEqual(now);
    for (const id of Object.keys(now)) expect(extents[id], id).toHaveLength(4);
  });
});
