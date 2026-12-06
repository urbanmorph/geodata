// Regenerates functions/lib/india-outline.json: India's outline (the india_boundary layer)
// simplified to TOLERANCE_M, shipped with the code so /api/v1/surface measures the distance
// to the coast or a land border without reading the 5 MB, 317,517-vertex parquet.
//
// Run it after india_boundary is rebaked (its parquet URL in catalog.json changes):
//
//     node scripts/gen-india-outline.mjs
//
// Until then the surface answer reads the new parquet itself (nearby-geometry.ts uses the
// copy only while the catalog names the parquet it came from), and
// tests/india-outline.test.ts fails to say this needs running.
//
// Douglas-Peucker keeps every vertex of the full outline within TOLERANCE_M of the copy
// and the copy within it of the full outline, so a distance moves by at most that much.
// Coordinates are kept to 1e-5 degree (about 1 m), each ring delta-coded.
import { asyncBufferFromUrl, parquetReadObjects } from 'hyparquet';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CATALOG = path.join(HERE, '..', '..', 'catalog.json');
const OUT = path.join(HERE, '..', 'functions', 'lib', 'india-outline.json');
const TOLERANCE_M = 100;
const Q = 1e5; // 1e-5 degree steps
const M_PER_DEG = (6371000 * Math.PI) / 180;

const layer = JSON.parse(fs.readFileSync(CATALOG, 'utf8')).layers.find((l) => l.id === 'india_boundary');
const url = layer?.parquet?.url;
if (!url) throw new Error('india_boundary has no parquet in catalog.json');

/** The polygons (ring lists) of a GeoJSON Polygon or MultiPolygon (hyparquet decodes GeoParquet geometry). */
function polygonsOf(g) {
  if (g?.type === 'Polygon') return [g.coordinates];
  if (g?.type === 'MultiPolygon') return g.coordinates;
  throw new Error(`india_boundary geometry is ${g?.type}: expected Polygon or MultiPolygon`);
}

/** Douglas-Peucker over one ring, in metres on a flat projection at the ring's latitude. */
function simplify(ring, tolM) {
  const kx = M_PER_DEG * Math.cos((ring.reduce((s, p) => s + p[1], 0) / ring.length) * Math.PI / 180);
  const xy = ring.map(([x, y]) => [x * kx, y * M_PER_DEG]);
  const keep = new Uint8Array(ring.length);
  keep[0] = keep[ring.length - 1] = 1;
  const stack = [[0, ring.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop();
    const [ax, ay] = xy[a], [bx, by] = xy[b];
    const dx = bx - ax, dy = by - ay, len2 = dx * dx + dy * dy;
    let far = -1, worst = tolM * tolM;
    for (let i = a + 1; i < b; i++) {
      const [px, py] = xy[i];
      const t = len2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2)) : 0;
      const ex = px - ax - t * dx, ey = py - ay - t * dy, d2 = ex * ex + ey * ey;
      if (d2 > worst) { worst = d2; far = i; }
    }
    if (far >= 0) { keep[far] = 1; stack.push([a, far], [far, b]); }
  }
  return ring.filter((_, i) => keep[i]);
}

/** A ring as delta-coded integers: x0, y0, then each step (in 1e-5 degree). */
function encode(ring) {
  const out = [];
  let px = 0, py = 0;
  for (const [x, y] of ring) {
    const qx = Math.round(x * Q), qy = Math.round(y * Q);
    out.push(qx - px, qy - py);
    px = qx; py = qy;
  }
  return out;
}

const [row] = await parquetReadObjects({ file: await asyncBufferFromUrl({ url }), utf8: false });
const { geometry, xmin, ymin, xmax, ymax, ...properties } = row;
const full = polygonsOf(geometry);
const polygons = full.map((rings) => rings.map((r) => simplify(r, TOLERANCE_M)));
const vertices = (ps) => ps.flat().reduce((s, r) => s + r.length, 0);

fs.writeFileSync(OUT, `${JSON.stringify({
  source: new URL(url).pathname.slice(1),
  tolerance_m: TOLERANCE_M,
  scale: 1 / Q,
  bbox: [xmin, ymin, xmax, ymax],
  properties: Object.fromEntries(Object.entries(properties).map(([k, v]) => [k, v instanceof Uint8Array ? new TextDecoder().decode(v) : v])),
  polygons: polygons.map((rings) => rings.map(encode)),
})}\n`);
console.log(`india-outline.json: ${polygons.length} polygons, ${vertices(full)} -> ${vertices(polygons)} vertices, ${fs.statSync(OUT).size} bytes`);
