// What the /c/<id> map app's screens share: the open map's settings (meta), the
// link it was opened with (ctx) and the MapLibre map, kept on one object (S) so
// every screen module reads and sets the same values. Plus the record types and
// small helpers they all use.
import type maplibregl from 'maplibre-gl';
import { apiJson, type Ctx } from './api';
import type { Field } from './schema/validate-record';
import type { GeomMode } from './geo/draw';
import { geomBucket } from './geo/bounds';
import { fetchAllPages } from './paging';
import { PALETTE } from '../../shared/brand.mjs';

export interface Counts { pending: number; published: number; total: number; rejected: number; }
export interface Meta {
  id: string; name: string; purpose: string; description: string | null; data_year: number | null; status: string; moderation: number; license: string;
  schema: { geometry: string[]; fields: Field[]; category?: string; basemap?: string; reference_layer?: { id: string; pmtiles_url: string } | null; mode?: string; data_saver?: boolean }; counts: Counts;
  /** Version of the settings as loaded: sent back as base_rev so a save never overwrites a newer one. */
  settings_rev?: string;
}
export interface Feature { id: string; geometry: { type: string; coordinates: number[] }; properties: Record<string, unknown>; }

export const app = document.getElementById('app')!;

/** The app's shared state: set at boot (or by the record editor), read everywhere. */
export const S = {} as { map: maplibregl.Map; meta: Meta; ctx: Ctx };

export const ACCENT = PALETTE.navyLink; // brand navy: reads on the light basemap, distinct from pending amber

export const NOUN: Record<GeomMode, string> = { point: 'point', line: 'line', polygon: 'area' };
export const nounFor = (geometryType: string): string => NOUN[geomBucket(geometryType) ?? 'point'];

export const cap = (s: string): string => s[0].toUpperCase() + s.slice(1);

// Every record of the map, optionally one status only (or just their shapes),
// page by page (the server
// returns at most 2000 a request), following its cursor so points that arrive
// meanwhile never repeat or push another off the end.
export function allRecords<T>(status?: string, geometryOnly = false): Promise<T[]> {
  const q = (status ? `&status=${status}` : '') + (geometryOnly ? '&fields=geometry' : '');
  return fetchAllPages(async (limit, after) => {
    const r = await apiJson<{ features?: T[]; next?: string | null }>(
      `/collections/${S.ctx.id}/records?limit=${limit}${after ? `&after=${encodeURIComponent(after)}` : ''}${q}`, S.ctx.token);
    return { items: r.features || [], next: r.next ?? null };
  }, 2000);
}
