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
  bins?: Bins;
};

/** A measure's shape (scripts/build_filter_stats.py): counts between edges, on steps chosen from the data. */
export type Bins = { edges: number[]; counts: number[] };

/** The control a column gets, or why it gets none. */
export type Affordance =
  | { kind: 'facet'; values: Array<{ v: string | number; n: number; label?: string }> }
  | { kind: 'search' }
  | { kind: 'code' }
  | { kind: 'range'; min: number; max: number; bins?: Bins }
  | { kind: 'date'; min: number; max: number }
  | { kind: 'boolean' }
  | { kind: 'drop'; reason: string };

const GEOM_NAME_RX = /^(geom|geometry|shape|wkb|wkt)$/i;
// Flat per-row bbox the bake adds for /api/v1/nearby row-group pruning.
const BBOX_NAME_RX = /^[xy](min|max)$/;
const ID_NAME_RX = /^(id|fid|objectid|gid|uuid|hash|geohash)$|_id$|^ogc_fid$|^orig_fid$|^InPoly_FID$/i;
/** What a drawing program wrote about the shape, not about the place. */
const SHAPE_STAT_RX = /^(shape_?_?(leng?|length|area)(_?\d+)?|st_(area|length|perimeter)\b.*|cent_[xy]|objectid_?\d+|fid_\d+|gid_\d+|tessellate|extrude|visibility|draworder|altitudemode|new_geom_i|gmrotation|globalid|gisglobalid)$|^st_(area|length)_|st(area|length)\(\)$|\.(area|len)$|^shape_?le(n|_)/i;
/** The map itself is the control for where a place is. */
const POSITION_RX = /^(lat|lng|lon|long_?|latitude|longitude|x|y|xcoord|ycoord|x_coord|y_coord)$|^(latitude|longitude)_|_?(latitude|longitude)(_deg|_dd|i)?$|^(lat|long?)_(deg|dd)$/i;
/** A code or number people know a place by: matched exactly, never a range ("districts 100 to 400" is no question). */
const CODE_RX = /(^|[_\s])(code|lgd|pincode)$|code_?\d*$|(^|[_\s])(no|num)\.?$|wardnum|^lgd_(st|dt|state_?|distri(ct)?)$|census_?(code)?_?20\d\d$|_lgd(_now|_?code)?$/i;
const CAMEL_CODE_RX = /[a-z](No|Num|Number|Code)$/;
const isCode = (name: string): boolean => (CODE_RX.test(name) || CAMEL_CODE_RX.test(name)) && !/pincode$/i.test(name);
/** A person's phone: in the data as published, but not a thing to search people by. */
const PHONE_RX = /mobile|phone|telephone/i;
const YEAR_RX = /(^|[_\s])(year|yr)$|year$/i;
const DATE_RX = /date|_at$/i;
/** How a row was made, not what it says: reachable under More filters only. */
const BOOKKEEPING_RX = /^(sources?|source_.*|remarks?|notes?|.*_ver|versions?|test|layer|match_.*|matched_in|lgd_match|lgd_layer|lgd_status|mached|drawn_as|listed_as|why_unmapped|wikidata|osm_type|as_of|join_key|status_?ver|layer_\d+|scale|supplement|.*_timestamp|remark\d*|year_stat|cf_population_source)$/i;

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

const isNumber = (t: ColumnType): boolean => t === 'int' || t === 'float';
/** Milliseconds since 1970, between 1973 and 2286. */
const isEpochMs = (col: ColumnStats): boolean => col.type === 'int' && DATE_RX.test(col.name)
  && typeof col.min === 'number' && typeof col.max === 'number' && col.min > 1e11 && col.max < 1e13;
/** 1, 2, 3 ... down the table: a row key, where a population of every ward is not. */
const countsRows = (col: ColumnStats, rows: number): boolean => col.type === 'int' && rows >= 50
  && typeof col.min === 'number' && typeof col.max === 'number'
  && col.distinct > 0.97 * rows * (1 - col.nullFrac) && col.max - col.min < 1.3 * rows;

export function pickAffordance(col: ColumnStats, rowCount: number): Affordance {
  const drop = (reason: string): Affordance => ({ kind: 'drop', reason });
  const { name, type, distinct } = col;
  if (type === 'geometry' || type === 'blob') return drop('geometry/blob');
  if (GEOM_NAME_RX.test(name)) return drop('geometry-like name');
  if (BBOX_NAME_RX.test(name)) return drop('bbox column');
  if (distinct <= 1) return drop('all-same');
  if (col.nullFrac > 0.95) return drop('mostly null');
  if (ID_NAME_RX.test(name)) return drop('id-like name');
  if (name.startsWith('_')) return drop('underscore-prefixed internal');
  if (SHAPE_STAT_RX.test(name)) return drop('about the shape, not the place');
  if (POSITION_RX.test(name)) return drop('a position: the map is the control');

  if (PHONE_RX.test(name)) return drop('a phone number');
  if (/[a-z]ID$/.test(name)) return drop('id-like name');

  if (type === 'bool') return { kind: 'boolean' };
  if (distinct === 2 && col.topValues && isBooleanByValues(col.topValues)) return { kind: 'boolean' };
  const { min, max } = col;
  if (isEpochMs(col)) return { kind: 'date', min: min as number, max: max as number };
  if (isCode(name)) return { kind: 'code' };
  if (countsRows(col, rowCount)) return drop('row number');

  if (isNumber(type)) {
    if (distinct <= (YEAR_RX.test(name) ? 50 : 20)) return { kind: 'facet', values: col.topValues ?? [] };
    if (typeof min === 'number' && typeof max === 'number') return { kind: 'range', min, max, ...(col.bins ? { bins: col.bins } : {}) };
    // Numeric without a min and max: fall through to string-style handling.
  }
  if (distinct <= 50) return { kind: 'facet', values: col.topValues ?? [] };
  return { kind: 'search' };
}

export type Arranged = { find: ColumnStats[]; groups: ColumnStats[]; amounts: ColumnStats[]; more: ColumnStats[] };
const SHOWN = { find: 3, groups: 4, amounts: 3 };

/** The panel, in the order people narrow a map: a place by its name, then a group, then an amount; every other
 *  column with a control is under More filters, so none is out of reach. `names`: the columns that name a place
 *  and say where it is, best first (the layer's line in scripts/layer_search.json); `onMap`: those the map itself
 *  carries, the one it is coloured by first, so the amounts shown first are ones it can draw. */
export function arrangeColumns(cols: ColumnStats[], rowCount: number, names: string[] = [], onMap: string[] = []): Arranged {
  const out: Arranged = { find: [], groups: [], amounts: [], more: [] };
  const place = (c: ColumnStats): number => { const i = names.indexOf(c.name); return i < 0 ? names.length : i; };
  const drawn = (c: ColumnStats): number => { const i = onMap.indexOf(c.name); return i === 0 ? 0 : i > 0 ? 1 : 2; };
  const put = (list: keyof typeof SHOWN, c: ColumnStats): void => { (out[list].length < SHOWN[list] ? out[list] : out.more).push(c); };
  const order = new Map(cols.map((c, i) => [c, i]));
  const usable = cols.map((c) => ({ c, kind: pickAffordance(c, rowCount).kind })).filter((x) => x.kind !== 'drop')
    // named columns first, then the fuller ones; otherwise as the data lists them
    .sort((a, b) => place(a.c) - place(b.c) || drawn(a.c) - drawn(b.c) || Math.round(a.c.nullFrac * 4) - Math.round(b.c.nullFrac * 4));
  for (const { c, kind } of usable) {
    const named = names.includes(c.name);
    if (BOOKKEEPING_RX.test(c.name) || (kind === 'code' && !named)) out.more.push(c);
    else if (kind === 'search' || kind === 'code') (named ? put('find', c) : out.more.push(c));
    else if (kind === 'range' || kind === 'date') put('amounts', c);
    else put('groups', c);
  }
  if (!out.find.length && !out.groups.length && !out.amounts.length) out.find = out.more.splice(0, SHOWN.find);
  out.more.sort((a, b) => order.get(a)! - order.get(b)!);
  return out;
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
      ...(c.bins ? { bins: c.bins } : {}),
    }));
}
