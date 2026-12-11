export function lngLatToTile(lng: number, lat: number, zoom: number): { x: number; y: number } {
  const n = 2 ** zoom;
  const x = Math.floor(((lng + 180) / 360) * n);
  const latRad = (lat * Math.PI) / 180;
  const y = Math.floor(((1 - Math.log(Math.tan(latRad) + 1 / Math.cos(latRad)) / Math.PI) / 2) * n);
  return { x: Math.min(Math.max(x, 0), n - 1), y: Math.min(Math.max(y, 0), n - 1) };
}

/** The longitude and latitude of point (px, py) of tile z/x/y (tile coordinates, 0 to
 *  `extent`). The latitude goes through Mercator: a straight line between the tile's north
 *  and south edges is up to ~12 m off in a zoom-10 tile and ~200 m in a zoom-8 one, mid-tile. */
export function tilePointToLngLat(z: number, x: number, y: number, px: number, py: number, extent: number): [number, number] {
  const n = 2 ** z;
  return [((x + px / extent) / n) * 360 - 180, tileToLat(y + py / extent, n)];
}

function tileToLat(y: number, n: number): number {
  return (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / n))) * 180) / Math.PI;
}

type Ring = [number, number][];

/** Twice a ring's signed area (shoelace): negative for an outer ring of an MVT polygon once
 *  its points are in lng/lat (clockwise in tile space, where y points down). */
function signedArea(ring: Ring): number {
  let sum = 0;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) sum += (ring[j][0] - ring[i][0]) * (ring[j][1] + ring[i][1]);
  return sum;
}

/** An MVT polygon feature's flat ring list (in lng/lat) as polygons. The spec (4.3.4.4)
 *  makes the first ring an exterior ring, so it always starts a polygon, even when an
 *  encoder wound it the wrong way; after it, each outer ring starts the next polygon and
 *  every other ring is a hole of the polygon before it. Used by locate and nearby alike. */
export function polygonsOfRings(rings: Ring[]): Ring[][] {
  const polys: Ring[][] = [];
  for (const ring of rings) {
    if (!polys.length || signedArea(ring) < 0) polys.push([ring]);
    else polys[polys.length - 1].push(ring);
  }
  return polys;
}
