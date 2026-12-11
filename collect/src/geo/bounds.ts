// The geometry check for every stored record: valid GeoJSON (RFC 7946), a
// vertex cap, and every vertex inside India. The bbox mirrors web's check in
// api/v1/locate (lat 6-38, lng 68-98); a record is rejected whole on any
// out-of-range vertex (spec → "POST /collections/:id/records", step 1).

export const INDIA_BBOX = [68, 6, 98, 38] as const; // [minLng, minLat, maxLng, maxLat]
const [MIN_LNG, MIN_LAT, MAX_LNG, MAX_LAT] = INDIA_BBOX;

/** One lng/lat inside India's bounding box. */
export const isInIndia = (lng: number, lat: number): boolean => lng >= MIN_LNG && lng <= MAX_LNG && lat >= MIN_LAT && lat <= MAX_LAT;

/** The point, line or polygon bucket a GeoJSON geometry type falls in. */
export function geomBucket(type: string | undefined): 'point' | 'line' | 'polygon' | null {
  if (type === 'Point' || type === 'MultiPoint') return 'point';
  if (type === 'LineString' || type === 'MultiLineString') return 'line';
  if (type === 'Polygon' || type === 'MultiPolygon') return 'polygon';
  return null;
}

/** Whether a geometry's bucket is one of the kinds a map accepts. */
export function geometryAllowed(geometry: unknown, allowed: string[]): boolean {
  const b = geomBucket((geometry as { type?: string } | null)?.type);
  return b !== null && allowed.includes(b);
}

export type GeometryResult = { ok: true } | { ok: false; error: string };

/** Most vertices one record's shape may have. A hand-drawn or walked area (the
 *  walk is simplified to 1.5 m) has tens to a few hundred; an imported ward or
 *  village boundary a few thousand. 10,000 positions are ~400 KB of JSON at
 *  most, so a record stays well inside its 2 MB body and D1's 2 MB row, and
 *  the 100,000 records a map may publish stay drawable. */
export const MAX_VERTICES = 10_000;

const OUT_OF_RANGE = 'lat must be 6-38, lng must be 68-98 (India bounding box)';
const POSITION = 'each position must be 2 or 3 numbers: [lng, lat] or [lng, lat, height]';
const TOO_MANY = `this shape has more than ${MAX_VERTICES.toLocaleString('en-IN')} vertices; simplify it and try again`;

type Check = (c: unknown, n: { vertices: number }) => string | null;

const position: Check = (p, n) => {
  if (!Array.isArray(p) || p.length < 2 || p.length > 3) return POSITION;
  if (!p.every((v) => typeof v === 'number' && Number.isFinite(v))) return `${POSITION}; coordinates must be numbers`;
  if (++n.vertices > MAX_VERTICES) return TOO_MANY;
  return isInIndia(p[0], p[1]) ? null : OUT_OF_RANGE;
};

/** A list of at least `min` items, each passing `item`; `part` names the member
 *  that fails (1-based) for Multi shapes. */
const listOf = (item: Check, min: number, tooFew: string, part?: string): Check => (c, n) => {
  if (!Array.isArray(c) || c.length < min) return tooFew;
  for (let i = 0; i < c.length; i++) {
    const e = item(c[i], n);
    if (e) return part && e !== TOO_MANY && e !== OUT_OF_RANGE ? `${part} ${i + 1}: ${e}` : e;
  }
  return null;
};

const samePosition = (a: number[], b: number[]) => a.length === b.length && a.every((v, i) => v === b[i]);

const ringList = listOf(position, 4, 'each Polygon ring needs at least 4 positions (3 corners, then the first again to close it)');
const ring: Check = (c, n) => ringList(c, n)
  ?? (samePosition((c as number[][])[0], (c as number[][]).at(-1)!) ? null : 'each Polygon ring must end where it starts (repeat the first position last)');

const point: Check = (c, n) => (Array.isArray(c) && Array.isArray(c[0])
  ? 'a Point has one position [lng, lat], not a list of them (use MultiPoint for several)'
  : position(c, n));
const line = listOf(position, 2, 'a LineString needs at least 2 positions');
const polygon = listOf(ring, 1, 'a Polygon needs at least one ring (a list of positions)');

const SHAPES: Record<string, Check> = {
  Point: point,
  MultiPoint: listOf(position, 1, 'a MultiPoint needs at least one position', 'MultiPoint position'),
  LineString: line,
  MultiLineString: listOf(line, 1, 'a MultiLineString needs at least one line', 'MultiLineString part'),
  Polygon: polygon,
  MultiPolygon: listOf(polygon, 1, 'a MultiPolygon needs at least one polygon', 'MultiPolygon part'),
};

/** The server's check on every shape it stores (add, edit, import) and the
 *  import preview's: valid RFC 7946 GeoJSON (positions of 2 or 3 finite
 *  numbers, lines of 2+ positions, closed rings of 4+), at most MAX_VERTICES
 *  vertices, every vertex inside India. A GeometryCollection is refused: a
 *  record is one point, line or area (see geomBucket). */
export function checkGeometry(geometry: unknown): GeometryResult {
  if (!geometry || typeof geometry !== 'object' || Array.isArray(geometry)) {
    return { ok: false, error: 'geometry must be a GeoJSON object with a type and coordinates' };
  }
  const { type, coordinates } = geometry as { type?: unknown; coordinates?: unknown };
  if (type === 'GeometryCollection') {
    return { ok: false, error: 'a GeometryCollection is not accepted: send each shape as its own point, line or area' };
  }
  const check = typeof type === 'string' && Object.hasOwn(SHAPES, type) ? SHAPES[type] : null;
  if (!check) return { ok: false, error: 'geometry type must be Point, LineString, Polygon, MultiPoint, MultiLineString or MultiPolygon' };
  const error = check(coordinates, { vertices: 0 });
  return error ? { ok: false, error } : { ok: true };
}
