import type { Env } from '../../_middleware';
import { loadCatalogVersioned } from '../../../lib/catalog-loader';
import { filterLayers, paginateResults, placeLookupHint, toApiLayer, type ApiLayer } from '../../../lib/catalog-api';
import { answerKey, cached, CACHE_CONTROL, EDGE_TTL } from '../../../lib/edge-cache';
import { apiError, json } from '../../../lib/http';
import { withLookups } from '../../../lib/lookups';
import { pointProfilesOn } from '../../../lib/point-profiles';
import { recordSearch } from '../../../lib/search-terms';
import { usageChannel } from '../../../lib/usage';
import { REALM_IDS } from '../../../../../shared/realms.mjs';
import { contributeUrl, requestLayerUrl } from '../../../../../shared/requested-by.mjs';

export const onRequestGet: PagesFunction<Env> = async (ctx) => {
  const url = new URL(ctx.request.url);
  const realm = url.searchParams.get('realm') || undefined;
  if (realm && !REALM_IDS.includes(realm)) return apiError(400, `Unknown realm "${realm}". Valid realms: ${REALM_IDS.join(', ')}.`);
  // Which lookup reads each layer, said only while the lookups are published.
  const shape: (l: ApiLayer) => ApiLayer = pointProfilesOn(ctx.env, url) ? withLookups : (l) => l;
  const { catalog, dataVersion } = await loadCatalogVersioned(ctx);
  const identity = `${dataVersion}${shape === withLookups ? '.lookups' : ''}`;

  // Filtered before the cache (a few hundred layers: cheap) so a cached answer still counts its search.
  // Counted on the first page only: a later page (offset > 0) is the same search, paged.
  const filtered = filterLayers(catalog.layers, {
    category: url.searchParams.get('category') || undefined,
    level: url.searchParams.get('level') || undefined,
    source: url.searchParams.get('source') || undefined,
    realm,
    q: url.searchParams.get('q') || undefined,
  }, catalog.level_meta);
  const searched = url.searchParams.get('q');
  if (searched && !(Number(url.searchParams.get('offset')) > 0)) recordSearch(ctx, searched, filtered.length, usageChannel(ctx.request.headers.get('user-agent')) ?? 'api');

  return cached(ctx, answerKey('layers', identity, url), EDGE_TTL.catalog, async () => {

    const page = paginateResults(
      filtered.map((l) => shape(toApiLayer(l, catalog))),
      {
        limit: Number(url.searchParams.get('limit')) || undefined,
        offset: Number(url.searchParams.get('offset')) || undefined,
      },
    );

    // A search that finds nothing says how to add the data (for someone who has it) or ask for the layer
    // (an agent can pass both on; the person chooses).
    const q = url.searchParams.get('q')?.trim();
    const offers = q && filtered.length === 0
      ? {
        contribute: { url: `${url.origin}${contributeUrl(q)}`,
          note: 'Have this data? Anyone can add it on the Contribute page: the file is checked, credited to whoever shares it, and published after review.' },
        request: { url: `${url.origin}${requestLayerUrl(q)}`,
          note: 'No layer matches. Anyone can request one, free: bharatlas checks it can be built from an open source.' },
      }
      : {};
    // "which ward am i in": the layers answer what exists; locate answers which one is here.
    const hint = q ? placeLookupHint(q, url.origin) : null;
    return json(200, { ...page, ...offers, ...(hint ? { locate: hint } : {}) }, { 'cache-control': CACHE_CONTROL.catalog });
  });
};
