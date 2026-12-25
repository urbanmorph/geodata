import { fetchAsset, loadCatalogVersioned, type AssetCtx } from './catalog-loader';
import { SITE_ORIGIN } from '../../../shared/brand.mjs';
import { answerKey, cached, CACHE_CONTROL, EDGE_TTL } from './edge-cache';
import { json } from './http';
import { layerIsNonCommercial, NC_NOTICE } from '../../../shared/licences.mjs';
import { realmOf } from '../../../shared/realms.mjs';
import { usesServerFilter } from '../../../shared/large-load.mjs';
import { requestedBy, supportedBy } from '../../../shared/requested-by.mjs';
import { LEVEL_META } from '../../../shared/level-meta.mjs';
import { buildPrimaryHaystack, expandAliases, searchMatches, townWords } from '../../../shared/search.mjs';
import townIndex from '../../../shared/town_index.json';
export interface CatalogLayer {
  /** How the map colours the layer; `classes` when it is by kind, the kind drawn on top first. */
  choropleth?: { column: string; classes?: { value: string }[] };
  id: string;
  level: string;
  source: string;
  rows: number | null;
  parquet?: { url: string; bytes: number | null } | null;
  pmtiles?: { url: string; bytes: number | null } | null;
  geojson?: { url: string; bytes: number | null } | null;
  kml?: { url: string; bytes: number | null } | null;
  shapefile?: { url: string; bytes: number | null } | null;
  licence?: string;
  /** Set for terms that forbid commercial use but aren't a licence id (e.g. "no commercial purposes"). */
  non_commercial?: boolean;
  /** publisher.role: the part a second source gave a layer bharatlas built ("village boundaries"). */
  attribution?: { primary?: { name: string; url: string }; publisher?: { name: string; url: string; role?: string } | null };
  category: string;
  provenance: string;
  notes?: string;
  tags?: string[];
  fetched_at?: string | null;
  /** Its dated releases, newest first (added by web/scripts/public-catalog.mjs from the release index). */
  versions?: LayerVersion[];
  /** Who requested the layer (shared/requested-by.mjs): credited as "Requested by". */
  requested_by?: { name?: string; handle?: string; anonymous?: boolean; line?: string; url?: string; logo?: string } | null;
  /** Who supports the layer (shared/requested-by.mjs): each credited as "Supported by" until their year ends. */
  supported_by?: { name?: string; url?: string; until?: string }[] | null;
  /** Tables without geometry that ship with the layer (a village -> seat list): downloads, and read through
   *  /schema and /query as <layer id>.<table id> (tableLayer). Never layers of their own. */
  tables?: LayerTable[];
}

type FileRef = { url: string; bytes: number | null };

/** A table that ships with a layer: its id is unique within the layer. */
export interface LayerTable {
  id: string;
  title: string;
  description?: string;
  rows: number | null;
  csv?: FileRef | null;
  parquet?: FileRef | null;
}

/** A table's id in the API: <layer id>.<table id>. A dot can't occur in a layer id, so the two never clash. */
const TABLE_ID = /^([a-zA-Z0-9_-]+)\.([a-zA-Z0-9_-]+)$/;
export const isTableId = (id: string): boolean => TABLE_ID.test(id);

/** The table a <layer id>.<table id> names, read as a layer (its parquet, rows and description, the
 *  layer's licence and credit) by /schema and /query; null when the id names no table. */
export function tableLayer(catalog: Pick<CatalogData, 'layers'>, id: string): CatalogLayer | null {
  const m = TABLE_ID.exec(id);
  if (!m) return null;
  const layer = catalog.layers.find((l) => l.id === m[1]);
  const table = layer?.tables?.find((t) => t.id === m[2]);
  if (!layer || !table) return null;
  const { level, source, licence, non_commercial, attribution, category, provenance, fetched_at } = layer;
  return { id, level, source, licence, non_commercial, attribution, category, provenance, fetched_at,
    rows: table.rows ?? null, parquet: table.parquet ?? null, notes: table.description };
}

/** Said when a table id reaches an endpoint that needs a map. */
export const notAMapError = (id: string): string =>
  `${id} is a table without geometry, not a map layer: read it with ${schemaPath(id)} and /api/v1/layers/${encodeURIComponent(id)}/query. nearby and locate don't apply.`;

/** A table as the layer's detail lists it: the id to read it by, its downloads and its schema. */
export type ApiTable = {
  id: string; title: string; description?: string; rows: number | null;
  downloads: Record<string, FileRef>; schema_url: string; note: string;
};

function toApiTable(layer: CatalogLayer, t: LayerTable): ApiTable {
  const id = `${layer.id}.${t.id}`;
  const downloads: Record<string, FileRef> = {};
  for (const fmt of ['csv', 'parquet'] as const) {
    const d = t[fmt];
    if (d?.url) downloads[fmt] = { url: d.url, bytes: d.bytes ?? null };
  }
  return { id, title: t.title, ...(t.description ? { description: t.description } : {}), rows: t.rows ?? null,
    downloads, schema_url: schemaPath(id),
    note: 'A table without geometry: use its id as the layer id for /schema and /query (get_layer_schema, query_layer). nearby and locate don\'t apply.' };
}

/** One dated release of a layer: cite it by its code, SHA-256 or w3id address. */
export interface LayerVersion {
  code: string;
  released: string;
  sha256: string;
  w3id: string;
  url: string;
}

export interface CatalogData {
  layers: CatalogLayer[];
  categories: Record<string, string>;
  levels: Record<string, { order: number; plural: string; path: string; category: string }>;
  level_meta: Record<string, { label: string; unit: string; description: string }>;
  level_order: string[];
  filter_stats?: Record<string, unknown>;
}

export interface LayerFilter {
  category?: string;
  /** below, ground or air (shared/realms.mjs). */
  realm?: string;
  level?: string;
  source?: string;
  q?: string;
}

export interface PaginationOpts {
  limit?: number;
  offset?: number;
}

export interface PaginatedResult<T> {
  data: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface ApiLayer {
  id: string;
  level: string;
  source: string;
  category: string;
  /** below, ground or air: where the layer sits (shared/realms.mjs, as on /layers). */
  realm: string;
  rows: number | null;
  provenance: string;
  licence?: string;
  attribution?: CatalogLayer['attribution'];
  notes?: string;
  downloads: Record<string, { url: string; bytes: number | null }>;
  /** Where to read the layer's columns and values (/api/v1/layers/{id}/schema); set when it has a parquet. */
  schema_url?: string;
  level_meta?: { label: string; unit: string; description: string };
  filter_stats?: unknown;
  non_commercial?: true;
  licence_notice?: string;
  versions?: LayerVersion[];
  /** In the detail of a layer that ships tables without geometry (LayerTable). */
  tables?: ApiTable[];
  /** Set on a layer someone requested: credit them as "Requested by <name>". */
  requested_by?: ApiRequestedBy;
  /** Set while anyone supports the layer: each supporter (until is the last day of their year), credited as
   *  "Supported by <names>". */
  supported_by?: { name: string; url?: string; until: string }[];
}

/** The requester's credit: a line, link and logo (an absolute URL to our SVG) only when given. */
type ApiRequestedBy = { name: string; line?: string; url?: string; logo?: string } | { handle: string } | { anonymous: true };

const credit = (c: { name: string; handle: string; line: string; url: string; logo: string; anonymous?: boolean }): ApiRequestedBy =>
  c.anonymous ? { anonymous: true } : !c.name && c.handle ? { handle: c.handle } : {
    name: c.name, ...(c.line ? { line: c.line } : {}), ...(c.url ? { url: c.url } : {}),
    ...(c.logo ? { logo: `${SITE_ORIGIN}${c.logo}` } : {}),
  };

function requestedFields(layer: CatalogLayer): Pick<ApiLayer, 'requested_by' | 'supported_by'> {
  const r = requestedBy(layer);
  const s = supportedBy(layer);
  return { ...(r ? { requested_by: credit(r) } : {}),
    ...(s.length ? { supported_by: s.map((x) => ({ name: x.name, ...(x.url ? { url: x.url } : {}), until: x.until })) } : {}) };
}

type LevelMeta = Record<string, { label?: string; description?: string }>;
const BUILTIN = LEVEL_META as LevelMeta;
// The towns a ward map holds (the all-India and West Bengal ones), so "panaji" finds it as the site search does.
const TOWN_WORDS = townWords(townIndex as { layers: string[]; towns: unknown[][] });

/** The layers that pass every filter. q matches as the site search does
 *  (shared/search.mjs searchMatches): word by word, filler words dropped, on
 *  what a layer is (title, level, id, tags) when any layer matches there, else
 *  on what it says (description, source, notes, category), else again without
 *  bare numbers. */
export function filterLayers(layers: CatalogLayer[], filter: LayerFilter, levelMeta: LevelMeta = {}): CatalogLayer[] {
  const kept = layers.filter((l) => {
    if (filter.category && l.category !== filter.category) return false;
    if (filter.realm && realmOf(l) !== filter.realm) return false;
    if (filter.level && l.level !== filter.level) return false;
    if (filter.source && l.source !== filter.source) return false;
    return true;
  });
  if (!filter.q) return kept;
  const matches = searchMatches(kept.map((l) => haystacksOf(l, levelMeta)), filter.q);
  return kept.filter((_, i) => matches[i]);
}

// A layer's two haystacks, built once per catalog (its layer objects and level_meta live as
// long as the isolate's cached catalog), keyed by both so another level_meta never reuses them.
const HAYSTACKS = new WeakMap<LevelMeta, WeakMap<CatalogLayer, { primary: string; body: string }>>();
function haystacksOf(l: CatalogLayer, levelMeta: LevelMeta): { primary: string; body: string } {
  let byLayer = HAYSTACKS.get(levelMeta);
  if (!byLayer) HAYSTACKS.set(levelMeta, (byLayer = new WeakMap()));
  let h = byLayer.get(l);
  if (!h) {
    const meta = BUILTIN[l.level] ?? levelMeta[l.level] ?? {};
    const primary = buildPrimaryHaystack({ label: meta.label, level: l.level, tags: [l.id, ...(l.tags || [])] });
    h = { primary, body: expandAliases(`${primary} ${meta.description || ''} ${l.source} ${l.notes || ''} ${l.category} ${TOWN_WORDS[l.id] || ''}`).toLowerCase() };
    byLayer.set(l, h);
  }
  return h;
}

// "which ward am i in", "my ward", "which district is this": a search for the unit at a place,
// which list_layers can't answer (it finds layers, not places) and locate can.
const PLACE_UNIT = '(ward|district|constituency|panchayat|tehsil|taluk|block|village|pincode)';
const PLACE_LOOKUP = new RegExp(`\\bwards?\\b.*\\b(my|number|no|am i)\\b|\\b(my|which|what)\\b.*\\b${PLACE_UNIT}s?\\b|\\b${PLACE_UNIT}s?\\b.*\\b(am i|is this|my)\\b`, 'i');

/** For a search that asks which unit a place is in, the call that answers it: locate with the place's
 *  lat/lng (the MCP's locate tool); null for any other search. */
export function placeLookupHint(q: string, origin: string): { url: string; note: string } | null {
  if (!PLACE_LOOKUP.test(q.replace(/[\u2018\u2019]/g, "'"))) return null;
  return {
    url: `${origin}/api/v1/locate?lat={lat}&lng={lng}`,
    note: 'This looks like a search for the ward, district or constituency at a place. The layers below hold them; '
      + 'to name the one at a point, call locate with its lat/lng (the MCP tool locate): it returns every boundary there, '
      + 'and the city ward for the 30+ cities with ward maps.',
  };
}

export function paginateResults<T>(items: T[], opts: PaginationOpts): PaginatedResult<T> {
  const limit = Math.min(Math.max(opts.limit ?? 100, 1), 500);
  const offset = Math.max(opts.offset ?? 0, 0);
  return {
    data: items.slice(offset, offset + limit),
    total: items.length,
    limit,
    offset,
  };
}

/** The layer's schema, as the API names its own routes (relative, as in /counts' Link header). */
export const schemaPath = (id: string): string => `/api/v1/layers/${encodeURIComponent(id)}/schema`;

/** Said with a column error: where to find the columns, and how where matches. */
export const schemaHint = (id: string): string =>
  `The layer's columns and their values are at ${schemaPath(id)}. where matching is exact, case-insensitive.`;

/** Said with an answer whose filter matched no row. */
export const noMatchHint = (id: string): string =>
  `No rows matched. where matching is exact, case-insensitive (no partial match): check the column names and values at ${schemaPath(id)}.`;

/** Where a layer's baked stats file is served (scripts/bake_filter_stats.py). */
export const statsPath = (id: string): string => `/api-data/filter-stats/${encodeURIComponent(id)}.json`;

const FORMATS = ['parquet', 'pmtiles', 'geojson', 'kml', 'shapefile'] as const;

/** Spread into every answer about a layer or its rows: a non-commercial layer says so, in a field and in words. */
export function ncFields(layer: Pick<CatalogLayer, 'licence' | 'non_commercial'>): { non_commercial?: true; licence_notice?: string } {
  return layerIsNonCommercial(layer) ? { non_commercial: true, licence_notice: NC_NOTICE } : {};
}

export function toApiLayer(layer: CatalogLayer, catalog: CatalogData, detail = false): ApiLayer {
  const downloads: Record<string, { url: string; bytes: number | null }> = {};
  for (const fmt of FORMATS) {
    const d = layer[fmt];
    if (d?.url) downloads[fmt] = { url: d.url, bytes: d.bytes ?? null };
  }
  const result: ApiLayer = {
    id: layer.id,
    level: layer.level,
    source: layer.source,
    category: layer.category,
    realm: realmOf(layer),
    rows: layer.rows,
    provenance: layer.provenance,
    licence: layer.licence,
    attribution: layer.attribution,
    notes: layer.notes,
    downloads,
    ...(layer.parquet?.url ? { schema_url: schemaPath(layer.id) } : {}),
    level_meta: catalog.level_meta?.[layer.id],
    ...ncFields(layer),
    ...requestedFields(layer),
  };
  if (detail && catalog.filter_stats?.[layer.id]) {
    result.filter_stats = catalog.filter_stats[layer.id];
  }
  if (detail) result.versions = layer.versions ?? [];
  if (detail && layer.tables?.length) result.tables = layer.tables.map((t) => toApiTable(layer, t));
  return result;
}

/** Layer detail: a layer over LARGE_FILTER_BYTES keeps its filter stats in
 *  /api-data/filter-stats/<id>.json, not in the catalog; add them from there.
 *  Smaller layers have a file too (for /schema), but their detail stays as it
 *  was: the stats come from the catalog or not at all. */
export async function attachFilterStats(ctx: AssetCtx, api: ApiLayer): Promise<ApiLayer> {
  if (api.filter_stats || !usesServerFilter({ parquet: api.downloads?.parquet })) return api;
  try {
    const r = await fetchAsset(ctx, statsPath(api.id));
    if (r.ok) return { ...api, filter_stats: await r.json() };
  } catch { /* no file: no stats */ }
  return api;
}

export function toApiCategory(catalog: CatalogData): Array<{ id: string; label: string; layer_count: number }> {
  const counts: Record<string, number> = {};
  for (const l of catalog.layers) counts[l.category] = (counts[l.category] || 0) + 1;
  return Object.entries(catalog.categories).map(([id, label]) => ({
    id,
    label,
    layer_count: counts[id] || 0,
  }));
}

export function toApiLevel(catalog: CatalogData): Array<{ id: string; order: number; plural: string; category: string }> {
  return Object.entries(catalog.levels)
    .map(([id, v]) => ({ id, order: v.order, plural: v.plural, category: v.category }))
    .sort((a, b) => a.order - b.order);
}

/** A GET handler answering { data: build(catalog) }, kept in the colo per data version (edge-cache.ts answerKey). */
export function catalogEndpoint(build: (catalog: CatalogData) => unknown): PagesFunction<{ ASSETS: Fetcher }> {
  return async (ctx) => {
    const { catalog, dataVersion } = await loadCatalogVersioned(ctx);
    return cached(ctx, answerKey('layers', dataVersion, new URL(ctx.request.url)), EDGE_TTL.catalog, async () =>
      json(200, { data: build(catalog) }, { 'cache-control': CACHE_CONTROL.catalog }));
  };
}
