// The checks every /api/v1 call that names a layer makes first: the id is
// well formed, a retired id answers 301 to its successor, the layer exists.
// Also the India point check shared by locate and nearby.
import { loadCatalogVersioned, type AssetCtx } from './catalog-loader';
import { isTableId, notAMapError, tableLayer, type CatalogData, type CatalogLayer } from './catalog-api';
import { retiredRedirect } from './retired-layers';
import { apiError } from './http';

export const LAYER_ID = /^[a-zA-Z0-9_-]+$/;

/** `version`: the deploy's (pages, ETags); `dataVersion`: the data's (API answer keys, colo-kept R2 bytes). */
export type ResolvedLayer = { layer: CatalogLayer; catalog: CatalogData; version: string; dataVersion: string; url: URL };

/**
 * The shared lookup behind every route that names a curated layer (/api/v1,
 * /view, /og/view): the id is well formed, a retired id answers 301, then the
 * catalog lookup. Each caller turns `invalid` and `missing` into its own error
 * response. A catalog that fails to load rejects; the caller decides on that too.
 */
export type LayerLookup =
  | ({ kind: 'found' } & ResolvedLayer)
  | { kind: 'invalid' }
  | { kind: 'moved'; response: Response }
  | { kind: 'missing'; catalog: CatalogData };

export async function findLayer(ctx: AssetCtx, id: string, url: URL, param?: string): Promise<LayerLookup> {
  if (!LAYER_ID.test(id)) return { kind: 'invalid' };
  const moved = retiredRedirect(url, id, param);
  if (moved) return { kind: 'moved', response: moved };
  const { catalog, version, dataVersion } = await loadCatalogVersioned(ctx);
  const layer = catalog.layers.find((l) => l.id === id);
  return layer ? { kind: 'found', layer, catalog, version, dataVersion, url } : { kind: 'missing', catalog };
}

/**
 * The layer a request names, or the response to send instead: 400 for a
 * malformed id, 301 for a retired one (same URL, successor id), 404 for an
 * unknown one. `param` names a query parameter holding the id (/nearby?layer=);
 * without it the id is the route's {id}. `missingStatus` keeps an endpoint's
 * documented status for an unknown id (/nearby has always said 400).
 */
export async function resolveLayer(
  ctx: AssetCtx & { params?: unknown },
  opts: { param?: string; missingStatus?: number; tables?: boolean } = {},
): Promise<ResolvedLayer | Response> {
  const url = new URL(ctx.request.url);
  const id = opts.param ? url.searchParams.get(opts.param) ?? '' : String((ctx.params as { id?: string })?.id ?? '');
  // A table's id (<layer>.<table>): read as a layer by the routes that take one (`tables`: /schema, /query);
  // anywhere else (nearby, locate, the map's routes) a 400 that says where to read it.
  if (isTableId(id)) {
    const { catalog, version, dataVersion } = await loadCatalogVersioned(ctx);
    const layer = tableLayer(catalog, id);
    if (!layer) return apiError(opts.missingStatus ?? 404, `Table ${id} not found`);
    if (!opts.tables) return apiError(400, notAMapError(id));
    return { layer, catalog, version, dataVersion, url };
  }
  const found = await findLayer(ctx, id, url, opts.param);
  switch (found.kind) {
    case 'invalid': return apiError(400, 'Invalid layer ID');
    case 'moved': return found.response;
    case 'missing': return apiError(opts.missingStatus ?? 404, `Layer ${id} not found`);
    default: return found;
  }
}

/** India's bounding box, as the API checks it. */
const INDIA = { latMin: 6, latMax: 38, lngMin: 68, lngMax: 98 };

/** lat and lng from the query, inside India's bounding box, or the error to answer with. */
export function parseIndiaPoint(sp: URLSearchParams): { lat: number; lng: number } | { error: string } {
  const lat = parseFloat(sp.get('lat') ?? '');
  const lng = parseFloat(sp.get('lng') ?? '');
  if (Number.isNaN(lat) || Number.isNaN(lng)) return { error: 'lat and lng query params are required' };
  if (lat < INDIA.latMin || lat > INDIA.latMax || lng < INDIA.lngMin || lng > INDIA.lngMax) {
    return { error: 'lat must be 6-38, lng must be 68-98 (India bounding box)' };
  }
  return { lat, lng };
}
