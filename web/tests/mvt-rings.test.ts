// MVT packs a (multi)polygon as a flat list of rings. The spec (2.1, 4.3.4.4) says the
// first ring of every polygon is its exterior ring, and an exterior ring is wound
// clockwise in tile space (negative signed area once in lng/lat). Before 12 Dec 2026
// locate (mvt-locate.ts) dropped every ring before the first clockwise one, while
// nearby (nearby-tiles.ts) kept them, so a feature whose first ring a tile encoder
// wound backwards was found by /nearby and missed by /locate. Both now share one rule.
import { describe, it, expect } from 'vitest';
// @ts-expect-error no types
import { fromGeojsonVt } from '@maplibre/vt-pbf';
import { polygonsOfRings } from '../functions/lib/tile-math';
import { findFeaturesAtPoint } from '../functions/lib/mvt-locate';
import { nearestInTiles } from '../functions/lib/nearby-tiles';

type C = [number, number];
const ccw: C[] = [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]; // positive signed area
const cw: C[] = [...ccw].reverse(); // negative: an outer ring in lng/lat
const hole: C[] = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8], [0.2, 0.2]];

describe('polygonsOfRings', () => {
  it('starts a polygon at each outer ring and puts holes in the polygon before them', () => {
    expect(polygonsOfRings([cw, hole, cw])).toEqual([[cw, hole], [cw]]);
  });
  it('keeps a first ring wound the wrong way as the exterior of the first polygon', () => {
    expect(polygonsOfRings([ccw, hole])).toEqual([[ccw, hole]]);
  });
  it('has no polygons for no rings', () => {
    expect(polygonsOfRings([])).toEqual([]);
  });
});

// A zoom-0 tile holding one square whose only ring is wound the wrong way
// (counter-clockwise in tile space). Hand-built: geojson-vt would rewind it.
function backwardsSquareTile(): ArrayBuffer {
  const ring = [[1000, 1000], [1000, 3000], [3000, 3000], [3000, 1000], [1000, 1000]];
  const buf: Uint8Array = fromGeojsonVt({ layer: { features: [{ type: 3, geometry: [ring], tags: { name: 'square' } }] } });
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength) as ArrayBuffer;
}

describe('a polygon whose first ring is wound backwards', () => {
  const data = backwardsSquareTile();
  it('is found by locate at a point inside it', () => {
    expect(findFeaturesAtPoint(data, 0, 0, 0, 0, 0)).toHaveLength(1);
  });
  it('is found by nearby at the same point, at distance 0', () => {
    const { features } = nearestInTiles([{ z: 0, x: 0, y: 0, data }], 0, 0, 10, { limit: 5, edge: false });
    expect(features).toHaveLength(1);
    expect(features[0].distance_km).toBe(0);
  });
});
