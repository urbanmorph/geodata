import { VectorTile } from '@mapbox/vector-tile';
import Pbf from 'pbf';
import { polygonsOfRings, tilePointToLngLat } from './tile-math';
import { pointInPolygon } from './point-in-polygon';
import { GIS_ARTEFACT_COLUMNS as JUNK_PROPS } from './junk-columns';

export interface LocateHit {
  layer_name: string;
  properties: Record<string, unknown>;
  /** The feature's id, when the tile has one (the merged point index's parquet row + 1). */
  id?: number;
}

/** The polygons of tile z/x/y holding the point; with `only`, of that tile layer alone. */
export function findFeaturesAtPoint(
  tileData: ArrayBuffer,
  z: number, x: number, y: number,
  lng: number, lat: number,
  only?: string,
): LocateHit[] {
  const tile = new VectorTile(new Pbf(tileData));
  const hits: LocateHit[] = [];

  for (const layerName of only === undefined ? Object.keys(tile.layers) : [only]) {
    const layer = tile.layers[layerName];
    if (!layer) continue;
    for (let i = 0; i < layer.length; i++) {
      const feat = layer.feature(i);
      if (feat.type !== 3) continue; // only polygons

      const rings = toGeoRings(feat, z, x, y, layer.extent);
      if (!rings.length) continue;

      // MultiPolygon: test each polygon separately
      const polys = polygonsOfRings(rings);
      for (const poly of polys) {
        if (pointInPolygon([lng, lat], poly)) {
          hits.push({ layer_name: layerName, properties: cleanProperties(feat.properties), ...(feat.id !== undefined ? { id: feat.id } : {}) });
          break;
        }
      }
    }
  }

  return hits;
}

function toGeoRings(
  feat: { loadGeometry(): { x: number; y: number }[][] },
  z: number, x: number, y: number,
  extent: number,
): [number, number][][] {
  return feat.loadGeometry().map((ring) => ring.map((p) => tilePointToLngLat(z, x, y, p.x, p.y, extent)));
}

// FIX #6: strip internal/computed fields from MVT properties (junk-columns.ts).

export function cleanProperties(props: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(props)) {
    if (!JUNK_PROPS.has(k.toLowerCase())) out[k] = v;
  }
  return out;
}
