// Parse an uploaded file into a common shape for the import mapping step.
// GeoJSON + CSV are pure (unit-tested in node); KML uses DOMParser (browser).

import { kml } from '@tmcw/togeojson';
import { readXmlGeo } from '../../../shared/geo-xml';

export type ImportFormat = 'geojson' | 'csv' | 'kml';

export interface ParsedFeature {
  geometry: unknown | null; // GeoJSON geometry, or null for CSV (built from lng/lat)
  props: Record<string, string>;
  id?: string; // a GeoJSON feature's own id, when it has one
}
export interface Parsed { columns: string[]; features: ParsedFeature[]; }

export function detectFormat(filename: string): ImportFormat | null {
  const ext = filename.toLowerCase().split('.').pop();
  if (ext === 'geojson' || ext === 'json') return 'geojson';
  if (ext === 'csv') return 'csv';
  if (ext === 'kml') return 'kml';
  return null;
}

/** A feature's own id, when it has a usable one. */
const idOf = (id: unknown): string | undefined => (typeof id === 'string' || typeof id === 'number' ? String(id) : undefined);
const asStr = (v: unknown): string => (v == null ? '' : Array.isArray(v) ? v.join('|') : String(v));

export function parseGeoJSON(text: string): Parsed {
  const doc = JSON.parse(text) as { type?: string; features?: unknown[]; properties?: unknown; geometry?: unknown };
  const feats = doc.type === 'FeatureCollection' ? (doc.features || []) : doc.type === 'Feature' ? [doc] : [];
  const columns = new Set<string>();
  const features: ParsedFeature[] = (feats as Array<{ id?: unknown; geometry?: unknown; properties?: Record<string, unknown> }>).map((f) => {
    const props: Record<string, string> = {};
    for (const [k, v] of Object.entries(f.properties || {})) { columns.add(k); props[k] = asStr(v); }
    const id = idOf(f.id);
    return { geometry: f.geometry ?? null, props, ...(id !== undefined ? { id } : {}) };
  });
  return { columns: [...columns], features };
}

// Minimal RFC-4180-ish CSV: quoted cells, "" escape, CR/LF tolerant.
export function parseCSVRows(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = '';
  let quoted = false;
  const s = text.replace(/\r\n?/g, '\n');
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (quoted) {
      if (ch === '"') { if (s[i + 1] === '"') { cell += '"'; i++; } else quoted = false; }
      else cell += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ',') { row.push(cell); cell = ''; }
    else if (ch === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; }
    else cell += ch;
  }
  if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
  return rows;
}

export function parseCSV(text: string): Parsed {
  const rows = parseCSVRows(text).filter((r) => r.some((c) => c.trim() !== ''));
  if (!rows.length) return { columns: [], features: [] };
  const header = rows[0].map((h) => h.trim());
  const features: ParsedFeature[] = rows.slice(1).map((r) => {
    const props: Record<string, string> = {};
    header.forEach((h, i) => { props[h] = (r[i] ?? '').trim(); });
    return { geometry: null, props };
  });
  return { columns: header, features };
}

// KML through @tmcw/togeojson, the parser web's /preview uses (shared/geo-xml.ts).
// <name>, <description>, Data and SimpleData become columns; the style keys
// togeojson adds do not. A MultiGeometry of one kind becomes its Multi shape.
const STYLE_KEY = /^(styleUrl|styleHash|styleMapHash|visibility|open|coordinateProperties)$|^(stroke|fill|icon)(-|$)|^label-/;

const cell = (v: unknown): string =>
  v != null && typeof v === 'object' && !Array.isArray(v)
    ? ('value' in v ? asStr((v as { value: unknown }).value) : JSON.stringify(v)) // an HTML description; a timespan
    : asStr(v);

const MULTI: Record<string, string> = { Point: 'MultiPoint', LineString: 'MultiLineString', Polygon: 'MultiPolygon' };
type Geom = { type: string; coordinates?: unknown; geometries?: Geom[] };

/** A GeometryCollection whose parts are all one kind, as its Multi shape; anything else as it is. */
function collapse(g: Geom | null): Geom | null {
  if (g?.type !== 'GeometryCollection' || !g.geometries?.length) return g;
  const parts = g.geometries.map(collapse) as Geom[];
  const kind = parts[0].type.replace(/^Multi/, '');
  if (!MULTI[kind] || !parts.every((p) => p.type.replace(/^Multi/, '') === kind)) return g;
  return { type: MULTI[kind], coordinates: parts.flatMap((p) => (p.type === kind ? [p.coordinates] : p.coordinates as unknown[])) };
}

export function parseKML(text: string): Parsed {
  const fc = readXmlGeo(text, kml);
  const columns = new Set<string>();
  const features: ParsedFeature[] = fc.features.map((f) => {
    const props: Record<string, string> = {};
    for (const [k, v] of Object.entries(f.properties || {})) {
      if (STYLE_KEY.test(k) || v == null) continue;
      columns.add(k);
      props[k] = cell(v).trim();
    }
    const id = idOf(f.id);
    return { geometry: collapse(f.geometry as Geom | null), props, ...(id !== undefined ? { id } : {}) };
  });
  return { columns: [...columns], features };
}

export function parseImport(text: string, format: ImportFormat): Parsed {
  if (format === 'geojson') return parseGeoJSON(text);
  if (format === 'csv') return parseCSV(text);
  return parseKML(text);
}
