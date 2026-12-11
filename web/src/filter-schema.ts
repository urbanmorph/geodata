// v4.2 commit 1: schema → affordance picker.
// Pure functions: no DOM, no DuckDB. Inputs are baked column stats (from
// scripts/build_filter_stats.py) or live-probed DESCRIBE output (commit 4).
// Outputs are an Affordance per column that the UI knows how to render.

export type ColumnType =
  | 'string'
  | 'int'
  | 'float'
  | 'bool'
  | 'date'
  | 'geometry'
  | 'blob';

export type ColumnStats = {
  name: string;
  type: ColumnType;
  distinct: number;
  nullFrac: number;
  min?: number | string;
  max?: number | string;
  // `label` is an optional display string for a top value — used to render
  // numeric state codes as their state names, etc. The filter still keys on
  // `v` (the actual data value); `label` only affects the chip text.
  topValues?: Array<{ v: string | number; n: number; label?: string }>;
};

export type Affordance =
  | { kind: 'facet'; values: Array<{ v: string | number; n: number; label?: string }> }
  | { kind: 'search' }
  | { kind: 'range'; min: number; max: number }
  | { kind: 'boolean' }
  | { kind: 'drop'; reason: string };

export const DISPLAY_CAP = 6;

// Below this row count, all-unique drops are skipped — small tables
// trivially have unique values even in genuinely useful columns.
export const ALL_UNIQUE_MIN_ROWS = 50;

const GEOM_NAME_RX = /^(geom|geometry|shape|wkb|wkt)$/i;
// Flat per-row bbox the bake adds for /api/v1/nearby row-group pruning.
const BBOX_NAME_RX = /^[xy](min|max)$/;
const ID_NAME_RX = /^(id|fid|objectid|gid|uuid|hash|geohash)$|_id$|^ogc_fid$|^orig_fid$|^InPoly_FID$/i;

/** Columns the panel never offers by name; the probe skips aggregating them. */
export function isUnofferedName(name: string): boolean {
  return GEOM_NAME_RX.test(name) || BBOX_NAME_RX.test(name) || ID_NAME_RX.test(name) || name.startsWith('_');
}

const BOOL_VALUE_SETS: Array<Set<string>> = [
  new Set(['0', '1']),
  new Set(['true', 'false']),
  new Set(['yes', 'no']),
  new Set(['y', 'n']),
];

function isBooleanByValues(top: Array<{ v: string | number; n: number }>): boolean {
  if (top.length !== 2) return false;
  const got = new Set(top.map((v) => String(v.v).trim().toLowerCase()));
  return BOOL_VALUE_SETS.some(
    (set) => set.size === got.size && [...set].every((x) => got.has(x)),
  );
}

export function pickAffordance(col: ColumnStats, rowCount: number): Affordance {
  if (col.type === 'geometry' || col.type === 'blob') {
    return { kind: 'drop', reason: 'geometry/blob' };
  }
  if (GEOM_NAME_RX.test(col.name)) {
    return { kind: 'drop', reason: 'geometry-like name' };
  }
  if (BBOX_NAME_RX.test(col.name)) return { kind: 'drop', reason: 'bbox column' };
  if (col.distinct <= 1) return { kind: 'drop', reason: 'all-same' };
  if (col.nullFrac > 0.95) return { kind: 'drop', reason: 'mostly null' };
  if (ID_NAME_RX.test(col.name)) return { kind: 'drop', reason: 'id-like name' };
  if (col.name.startsWith('_')) return { kind: 'drop', reason: 'underscore-prefixed internal' };

  // Boolean check must come before near-constant so {0,1} and {yes,no}
  // aren't swallowed by the numeric-constant heuristic.
  if (col.type === 'bool') return { kind: 'boolean' };
  if (col.distinct === 2 && col.topValues && isBooleanByValues(col.topValues)) {
    return { kind: 'boolean' };
  }

  // Near-constant: if distinct <= 3 and all values are numeric-looking
  // (e.g., tessellate=-1, extrude=0, visibility=-1), it's technical metadata.
  if (col.distinct <= 3 && col.topValues?.length) {
    const allNumeric = col.topValues.every((v) => /^-?\d+(\.\d+)?$/.test(String(v.v).trim()));
    if (allNumeric) return { kind: 'drop', reason: 'near-constant numeric' };
  }

  // High-precision floats that are unique per row are computed geometry
  // stats (area, length, perimeter) regardless of column name.
  if (col.type === 'float' && rowCount >= 10) {
    const nonNull = rowCount * (1 - col.nullFrac);
    if (nonNull > 0 && col.distinct / nonNull > 0.9) {
      return { kind: 'drop', reason: 'per-row float (likely computed stat)' };
    }
  }

  // High-uniqueness INT columns are almost always OBJECTID-style row keys
  // with no filter value. Floats with high uniqueness, by contrast, are
  // typically measurements (area_sqkm, shape_length) — keep them as a range
  // slider. High-uniqueness strings (village_name etc.) are search targets.
  if (rowCount >= ALL_UNIQUE_MIN_ROWS && col.distinct > 50 && col.type === 'int') {
    const nonNull = rowCount * (1 - col.nullFrac);
    if (nonNull > 0 && col.distinct / nonNull > 0.97) {
      return { kind: 'drop', reason: 'all-unique' };
    }
  }

  if (col.type === 'int' || col.type === 'float' || col.type === 'date') {
    if (col.distinct <= 20) return { kind: 'facet', values: col.topValues ?? [] };
    if (typeof col.min === 'number' && typeof col.max === 'number') {
      return { kind: 'range', min: col.min, max: col.max };
    }
    // Numeric without baked min/max: fall through to string-style handling.
  }

  if (col.distinct <= 50) return { kind: 'facet', values: col.topValues ?? [] };
  return { kind: 'search' };
}

const KIND_PRIORITY: Record<Affordance['kind'], number> = {
  facet: 5,
  boolean: 4,
  range: 3,
  search: 1,
  drop: 0,
};

// A search box over up to this many values ranks above one over more: a column
// you can browse (ward names) is a better filter than one of near-unique strings.
const BROWSABLE_SEARCH_MAX = 2000;

function priority(kind: Affordance['kind'], col: ColumnStats): number {
  return kind === 'search' && col.distinct <= BROWSABLE_SEARCH_MAX ? 2 : KIND_PRIORITY[kind];
}

export function rankColumns(cols: ColumnStats[], rowCount: number): ColumnStats[] {
  return cols
    .map((c) => ({ c, aff: pickAffordance(c, rowCount) }))
    .filter((x) => x.aff.kind !== 'drop')
    .map((x) => ({
      c: x.c,
      score: priority(x.aff.kind, x.c) * 10 + (1 - x.c.nullFrac),
    }))
    .sort((a, b) => b.score - a.score)
    .slice(0, DISPLAY_CAP)
    .map((x) => x.c);
}

/** Where the Filter panel's columns come from: the catalog's baked stats when
 *  there are some; otherwise the in-browser probe, which scans the whole parquet
 *  and so is never used for a layer over LARGE_FILTER_BYTES ('none': no panel). */
export function columnStatsSource(hasBaked: boolean, serverFilter: boolean): 'baked' | 'probe' | 'none' {
  if (hasBaked) return 'baked';
  return serverFilter ? 'none' : 'probe';
}

/** A layer's baked filter stats as the panel's columns: the baked field names
 *  renamed, and of each group of columns carrying the same information
 *  (state_lgd, stcode11, stname) only the canonical one kept. */
export function columnsFromBaked(baked: import('./catalog').LayerFilterStats): ColumnStats[] {
  const drop = new Set<string>();
  for (const g of baked.column_groups ?? []) {
    for (const m of g.members) if (m !== g.canonical) drop.add(m);
  }
  return baked.columns
    .filter((c) => !drop.has(c.name))
    .map((c) => ({
      name: c.name,
      type: c.type,
      distinct: c.distinct,
      nullFrac: c.null_frac,
      min: c.min,
      max: c.max,
      topValues: c.top_values,
    }));
}
