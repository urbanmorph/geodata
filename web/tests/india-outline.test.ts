import { describe, it, expect } from 'vitest';
import catalogJson from '../../catalog.json';
import { nearbyByGeometry } from '../functions/lib/nearby-geometry';
import { r2KeyFromLayer } from '../functions/lib/parquet-r2';
import type { CatalogData } from '../functions/lib/catalog-api';
import OUTLINE from '../functions/lib/india-outline.json';

// India's outline (india_boundary: one 5 MB, 317,517-vertex polygon) was read whole on every
// fresh isolate for one number, the distance to the coast or a land border. The surface
// answer now measures to a copy simplified to 100 m that ships with the code
// (scripts/gen-india-outline.mjs), as long as the catalog names the parquet it came from.
const catalog = catalogJson as unknown as CatalogData;
const layer = catalog.layers.find((l) => l.id === 'india_boundary')!;
const noReads = new Proxy({}, { get: () => () => { throw new Error('R2 was read'); } }) as unknown as R2Bucket;

// Distances to the full outline (shapely on the published parquet, the same flat measure).
const FULL: Array<[string, number, number, number]> = [
  ['Bengaluru', 12.9716, 77.5946, 264.424], ['Mumbai', 19.076, 72.8777, 4.776], ['Delhi', 28.6139, 77.209, 279.873],
  ['Kathmandu', 27.7172, 85.324, 80.985], ['Nagpur', 21.1458, 79.0882, 561.913], ['Bay of Bengal', 15, 88, 545.029],
  ['Great Nicobar', 7, 93.9, 1.089], ['Kochi', 9.9312, 76.2673, 2.143],
];

describe("India's outline, bundled", () => {
  it('was simplified from the parquet the catalog names (re-run scripts/gen-india-outline.mjs after a rebake)', () => {
    expect(OUTLINE.source).toBe(r2KeyFromLayer(layer));
  });

  it('answers within the simplification tolerance, with no read', async () => {
    for (const [, lat, lng, km] of FULL) {
      const r = await nearbyByGeometry(lat, lng, 3000, 'india_boundary', catalog, noReads, { limit: 1, edge: true });
      expect(r.total).toBe(1);
      expect(Math.abs(r.features[0].distance_km - km)).toBeLessThanOrEqual(OUTLINE.tolerance_m / 1000);
    }
  });

  it('a catalog naming another parquet (a rebake) reads that parquet, not the stale copy', async () => {
    const rebaked = { layers: [{ ...layer, parquet: { url: 'https://data.bharatlas.com/reference/india_boundary.00000000.parquet', bytes: 1 } }] } as unknown as CatalogData;
    await expect(nearbyByGeometry(12.97, 77.59, 3000, 'india_boundary', rebaked, noReads, { limit: 1, edge: true })).rejects.toThrow('R2 was read');
  });
});
