import { describe, it, expect } from 'vitest';
import { checkGeometry, INDIA_BBOX, MAX_VERTICES, geomBucket, geometryAllowed } from '../src/geo/bounds';

// Step 1 of the record write path (spec → "POST /collections/:id/records"):
// every coordinate must lie in the India bbox; reject the whole record on any
// out-of-range vertex. Mirrors web/api/v1/locate's check (lat 6-38, lng 68-98).
describe('checkGeometry: India bounds', () => {
  it('accepts a point inside India (Bengaluru)', () => {
    expect(checkGeometry({ type: 'Point', coordinates: [77.7176, 12.9899] }).ok).toBe(true);
  });

  it('rejects a point outside India (lng too high)', () => {
    const r = checkGeometry({ type: 'Point', coordinates: [100.5, 12.9] });
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.error).toMatch(/68-98|India/);
  });

  it('accepts a LineString fully inside', () => {
    expect(checkGeometry({ type: 'LineString', coordinates: [[77.5, 12.9], [77.6, 13.0]] }).ok).toBe(true);
  });

  it('rejects a LineString with ANY out-of-range vertex', () => {
    expect(checkGeometry({ type: 'LineString', coordinates: [[77.5, 12.9], [200, 13.0]] }).ok).toBe(false);
  });

  it('accepts a Polygon inside (walks nested rings)', () => {
    const poly = { type: 'Polygon', coordinates: [[[77.5, 12.9], [77.6, 12.9], [77.6, 13.0], [77.5, 12.9]]] };
    expect(checkGeometry(poly).ok).toBe(true);
  });

  it('accepts a MultiPolygon inside (deeper nesting)', () => {
    const mp = { type: 'MultiPolygon', coordinates: [[[[77.5, 12.9], [77.6, 12.9], [77.6, 13.0], [77.5, 12.9]]]] };
    expect(checkGeometry(mp).ok).toBe(true);
  });

  it('treats the bbox edges as inclusive (68,6 and 98,38)', () => {
    expect(checkGeometry({ type: 'Point', coordinates: [68, 6] }).ok).toBe(true);
    expect(checkGeometry({ type: 'Point', coordinates: [98, 38] }).ok).toBe(true);
  });

  it('rejects malformed geometry rather than passing it', () => {
    expect(checkGeometry(null).ok).toBe(false);
    expect(checkGeometry({ type: 'Point' }).ok).toBe(false);
    expect(checkGeometry({ type: 'Point', coordinates: ['a', 'b'] }).ok).toBe(false);
    expect(checkGeometry({ type: 'Weird', coordinates: [1, 2] }).ok).toBe(false);
  });

  it('exposes the India bbox as [minLng, minLat, maxLng, maxLat]', () => {
    expect(INDIA_BBOX).toEqual([68, 6, 98, 38]);
  });
});

describe('geomBucket', () => {
  it('puts each GeoJSON type in its point, line or polygon bucket', () => {
    expect(['Point', 'MultiPoint', 'LineString', 'MultiLineString', 'Polygon', 'MultiPolygon'].map(geomBucket))
      .toEqual(['point', 'point', 'line', 'line', 'polygon', 'polygon']);
  });
  it('has no bucket for anything else', () => {
    expect(geomBucket('GeometryCollection')).toBeNull();
    expect(geomBucket(undefined)).toBeNull();
    expect(geomBucket('')).toBeNull();
  });
});

describe('geometryAllowed', () => {
  it('is true when the geometry\'s bucket is one the map accepts', () => {
    expect(geometryAllowed({ type: 'MultiPolygon' }, ['point', 'polygon'])).toBe(true);
    expect(geometryAllowed({ type: 'LineString' }, ['point'])).toBe(false);
  });
  it('is false for a missing or unknown type', () => {
    expect(geometryAllowed(null, ['point'])).toBe(false);
    expect(geometryAllowed({ type: 'GeometryCollection' }, ['point', 'line', 'polygon'])).toBe(false);
  });
});

// Audit 2026-12-12 B1: the shape itself must be valid GeoJSON (RFC 7946), not
// just inside India. Each of these used to pass.
describe('checkGeometry: RFC 7946 shape rules', () => {
  const A = [77.5, 12.9], B = [77.6, 12.9], C = [77.6, 13.0];
  const ring = [A, B, C, A];
  const refuse = (g: unknown, why: RegExp) => {
    const r = checkGeometry(g);
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.error).toMatch(why);
  };

  it('refuses a Point whose coordinates are a list of positions', () => {
    refuse({ type: 'Point', coordinates: [[70, 20], [71, 21]] }, /Point.*one position/);
  });
  it('refuses a Polygon with no ring (positions where rings belong)', () => {
    refuse({ type: 'Polygon', coordinates: [[70, 20], [71, 21]] }, /ring|position/);
    refuse({ type: 'Polygon', coordinates: [] }, /at least one ring/);
  });
  it('refuses a one-position LineString', () => {
    refuse({ type: 'LineString', coordinates: [[70, 20]] }, /at least 2 positions/);
  });
  it('refuses a ring that is not closed', () => {
    refuse({ type: 'Polygon', coordinates: [[A, B, C, [77.5, 13.0]]] }, /end where it starts/);
  });
  it('refuses a ring with fewer than 4 positions', () => {
    refuse({ type: 'Polygon', coordinates: [[A, B, A]] }, /at least 4 positions/);
  });
  it('refuses non-numeric, NaN or infinite coordinates', () => {
    refuse({ type: 'Point', coordinates: ['77.5', 12.9] }, /numbers/);
    refuse({ type: 'Point', coordinates: [NaN, 12.9] }, /numbers/);
    refuse({ type: 'LineString', coordinates: [A, [Infinity, 12]] }, /numbers/);
    refuse({ type: 'Point', coordinates: [77.5, null] }, /numbers/);
  });
  it('refuses positions with fewer than 2 numbers or more than 3', () => {
    refuse({ type: 'Point', coordinates: [77.5] }, /2 or 3 numbers/);
    refuse({ type: 'LineString', coordinates: [A, []] }, /2 or 3 numbers/);
    refuse({ type: 'Point', coordinates: [77.5, 12.9, 1, 2] }, /2 or 3 numbers/);
  });
  it('refuses a MultiPolygon with one bad member, naming the part', () => {
    refuse({ type: 'MultiPolygon', coordinates: [[ring], [[A, B, C]]] }, /part 2.*at least 4 positions/);
    refuse({ type: 'MultiPolygon', coordinates: [] }, /at least one/);
  });
  it('refuses a bad MultiLineString or MultiPoint member', () => {
    refuse({ type: 'MultiLineString', coordinates: [[A, B], [A]] }, /part 2.*at least 2 positions/);
    refuse({ type: 'MultiPoint', coordinates: [A, 'x'] }, /2 or 3 numbers/);
    refuse({ type: 'MultiPoint', coordinates: [] }, /at least one/);
  });
  it('refuses a GeometryCollection (collect stores one point, line or area per record)', () => {
    refuse({ type: 'GeometryCollection', geometries: [{ type: 'Point', coordinates: A }] }, /GeometryCollection/);
  });
  it('refuses an unknown type or a missing shape in plain words', () => {
    refuse(null, /geometry/);
    refuse({ type: 'Circle', coordinates: A }, /Point, LineString, Polygon/);
    refuse({ type: 'Point' }, /numbers|position/);
  });
  it(`refuses a shape with more than ${MAX_VERTICES} vertices, and accepts one at the cap`, () => {
    const line = (n: number) => Array.from({ length: n }, (_, i) => [70 + (i % 1000) / 1000, 20 + Math.floor(i / 1000) / 100]);
    expect(checkGeometry({ type: 'LineString', coordinates: line(MAX_VERTICES) }).ok).toBe(true);
    refuse({ type: 'LineString', coordinates: line(MAX_VERTICES + 1) }, /10,000 vertices/);
    // counted across all parts of a Multi shape
    refuse({ type: 'MultiLineString', coordinates: [line(MAX_VERTICES / 2), line(MAX_VERTICES / 2 + 1)] }, /10,000 vertices/);
  });
  it('keeps valid shapes working: a 3D position, a polygon with a hole, multi shapes', () => {
    const hole = [[77.52, 12.92], [77.53, 12.92], [77.53, 12.93], [77.52, 12.92]];
    for (const g of [
      { type: 'Point', coordinates: [77.5, 12.9, 920] },
      { type: 'MultiPoint', coordinates: [A, B] },
      { type: 'LineString', coordinates: [A, B] },
      { type: 'MultiLineString', coordinates: [[A, B], [B, C]] },
      { type: 'Polygon', coordinates: [ring, hole] },
      { type: 'MultiPolygon', coordinates: [[ring], [ring, hole]] },
    ]) expect(checkGeometry(g)).toEqual({ ok: true });
  });
  it('still reports a vertex outside India in a well-formed shape', () => {
    refuse({ type: 'Polygon', coordinates: [[A, B, [120, 13], A]] }, /68-98/);
  });
});
