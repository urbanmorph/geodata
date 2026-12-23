// v4.2 commit 2: build SQL WHERE + MapLibre filter expressions from the
// user's active filter state. Pure: no DOM, no DuckDB. The same ActiveFilter
// list drives:
//   - DuckDB-WASM exports + row-count queries (via whereClause)
//   - in-tile repaint (via buildMaplibreFilter), when the filter column
//     is present as a PMTiles feature property
//   - the API's filter for large layers (the same FilterSpec, shared/filter-spec.ts)
// All three pick the same rows (tests/filter-parity.test.ts).

import type { FilterSpecification } from 'maplibre-gl';
import type { FilterSpec } from '../../shared/filter-spec';
import type { ColumnStats } from './filter-schema';
import { columnLabel } from './column-label';

export type ActiveFilter = FilterSpec;

export function escIdent(s: string): string {
  return `"${s.replace(/"/g, '""')}"`;
}

/** A SQL string literal (also how a parquet URL goes into FROM). */
export function escString(s: string): string {
  return `'${s.replace(/'/g, "''")}'`;
}

// Escape % and _ wildcards (and backslash, the escape char itself) so the
// ILIKE pattern matches literally what the user typed.
function escLike(s: string): string {
  return s.replace(/\\/g, '\\\\').replace(/%/g, '\\%').replace(/_/g, '\\_');
}

// A value's text, lowercased: how `in` and `bool` compare (shared/filter-spec.ts).
const asText = (v: string | number | boolean) => String(v).toLowerCase();
const textSql = (col: string) => `lower(CAST(${escIdent(col)} AS VARCHAR))`;
// DuckDB's text of 5.0 is "5.0" where JavaScript's is "5": a number value also
// matches a numeric column by its value (never a text column holding "05").
const isNumericSql = (col: string) =>
  `(typeof(${escIdent(col)}) IN ('TINYINT', 'SMALLINT', 'INTEGER', 'BIGINT', 'HUGEINT', 'UTINYINT', 'USMALLINT', ` +
  `'UINTEGER', 'UBIGINT', 'FLOAT', 'DOUBLE') OR typeof(${escIdent(col)}) LIKE 'DECIMAL%')`;
// A BigInt (DuckDB's COUNT and BIGINT values) counts as the number it holds.
const numbersOf = (values: Array<string | number | bigint>) =>
  values.map((v) => (typeof v === 'bigint' ? Number(v) : v)).filter((v): v is number => typeof v === 'number' && Number.isFinite(v));

/** The filters as one SQL condition, without WHERE ('' when none applies). */
export function whereClause(filters: ActiveFilter[]): string {
  const parts: string[] = [];
  for (const f of filters) {
    if (f.kind === 'in') {
      if (!f.values.length) continue;
      const text = `${textSql(f.col)} IN (${f.values.map((v) => escString(asText(v))).join(', ')})`;
      const nums = numbersOf(f.values);
      parts.push(nums.length
        ? `(${text} OR (${isNumericSql(f.col)} AND CAST(${escIdent(f.col)} AS DOUBLE) IN (${nums.join(', ')})))`
        : text);
    } else if (f.kind === 'range') {
      const conds: string[] = [];
      if (f.min != null) conds.push(`${escIdent(f.col)} >= ${f.min}`);
      if (f.max != null) conds.push(`${escIdent(f.col)} <= ${f.max}`);
      if (conds.length) parts.push(conds.join(' AND '));
    } else if (f.kind === 'search') {
      const q = f.q.trim();
      if (!q) continue;
      parts.push(
        `CAST(${escIdent(f.col)} AS VARCHAR) ILIKE ${escString('%' + escLike(q) + '%')} ESCAPE '\\'`,
      );
    } else if (f.kind === 'bool') {
      parts.push(`${textSql(f.col)} = ${escString(String(f.v))}`);
    }
  }
  return parts.join(' AND ');
}

// The search box's suggestions: up to 8 distinct values containing q, with % and _
// matched literally (the same escaping as the search filter itself).
export function typeaheadSQL(parquetUrl: string, col: string, q: string): string {
  const c = `${escIdent(col)}::VARCHAR`;
  return `SELECT DISTINCT ${c} AS v FROM ${escString(parquetUrl)} ` +
    `WHERE ${c} ILIKE ${escString('%' + escLike(q) + '%')} ESCAPE '\\' ORDER BY v LIMIT 8`;
}

// Whether the map can draw the filter: every filtered column is a property of the
// layer's tiles. Null keys (no tile loaded yet) means unknown, so the filter is kept.
export function filterColumnsInTiles(filters: ActiveFilter[], tileKeys: Set<string> | null): boolean {
  return !tileKeys || filters.every((f) => tileKeys.has(f.col));
}

/** Tile columns that tell the layer's features apart, to draw a filter's matches by when the tiles leave out the
 *  column it is on: one that is nearly unique (`sure`), else the most varied few together (a block's name, district
 *  and state), which the caller checks. Null when the tiles have none. */
export function drawKeyOf(cols: ColumnStats[], rows: number, tileKeys: Set<string> | null): { cols: string[]; sure: boolean } | null {
  const usable = cols.filter((c) => tileKeys?.has(c.name) && (c.type === 'int' || c.type === 'string') && c.distinct > 1)
    .sort((a, b) => b.distinct - a.distinct);
  const one = usable.find((c) => c.nullFrac < 0.01 && c.distinct > UNIQUE * rows);
  if (one) return { cols: [one.name], sure: true };
  return usable.length > 1 ? { cols: usable.slice(0, 3).map((c) => c.name), sure: false } : null;
}
/** Nearly every value on one row only. */
export const UNIQUE = 0.97;

/** Those columns as one text, in SQL and in a MapLibre expression alike. */
export const keySQL = (cols: string[]): string => cols.map((c) => `coalesce(CAST(${escIdent(c)} AS VARCHAR), '')`).join(" || '|' || ");
export const keysFilter = (cols: string[], values: string[]): FilterSpecification => {
  const text = cols.flatMap((c, i) => [...(i ? ['|'] : []), ['to-string', ['get', c]]]);
  // `match` looks a value up; `in` walks the whole list for every feature (2.3 s against 6 ms for 20,000)
  return ['match', cols.length > 1 ? ['concat', ...text] : text[0], values, true, false] as unknown as FilterSpecification;
};

// Resolve an ActiveFilter to the LGD state codes it selects, when (and only
// when) the user picked exactly one IN filter on a known state column. Used
// by the R2 pre-baked-extract fast path (filter.ts). Returns [] when the
// filter doesn't address state.
const STATE_CODE_COL = /^state_lgd$/i;
const STATE_NAME_COL = /^(stname|state|state_name)$/i;

export function resolveStateCodes(
  filters: ActiveFilter[],
  stateNameToCode: Map<string, number>,
): number[] {
  if (filters.length !== 1) return [];
  const f = filters[0];
  if (f.kind !== 'in') return [];
  let codes: (number | undefined)[] = [];
  if (STATE_CODE_COL.test(f.col)) {
    codes = f.values.map((v) => (typeof v === 'number' ? v : Number(v)));
  } else if (STATE_NAME_COL.test(f.col)) {
    codes = f.values.map((v) => stateNameToCode.get(String(v).toLowerCase()));
  }
  // All or nothing: dropping an unmapped value would silently narrow the export.
  return codes.every((c) => c != null && Number.isFinite(c)) ? (codes as number[]) : [];
}

export type MaplibreFilter = FilterSpecification | null;

// MapLibre tile-property filter. Returns null when no filter applies, or
// when the filter kind can't be pushed down (search). Callers can still run
// the SQL path against DuckDB and either route to a pre-baked extract or
// build an ID-list filter (the tier-2 repaint described in the RFC).
export function buildMaplibreFilter(filters: ActiveFilter[]): MaplibreFilter {
  const exprs: unknown[][] = [];
  for (const f of filters) {
    if (f.kind === 'in') {
      if (!f.values.length) continue;
      const text = ['in', ['downcase', ['to-string', ['get', f.col]]], ['literal', f.values.map(asText)]];
      const nums = numbersOf(f.values);
      exprs.push(nums.length ? ['any', text, ['in', ['get', f.col], ['literal', nums]]] : text);
    } else if (f.kind === 'range') {
      const conds: unknown[][] = [];
      if (f.min != null) conds.push(['>=', ['get', f.col], f.min]);
      if (f.max != null) conds.push(['<=', ['get', f.col], f.max]);
      if (conds.length === 1) exprs.push(conds[0]);
      else if (conds.length > 1) exprs.push(['all', ...conds]);
    } else if (f.kind === 'bool') {
      exprs.push(['==', ['downcase', ['to-string', ['get', f.col]]], String(f.v)]);
    } else if (f.kind === 'search') {
      // Case-insensitive "contains", mirroring the SQL ILIKE '%q%'. MapLibre's
      // `["in", needle, haystack]` does substring matching when haystack is a
      // string; downcase both sides so the in-tile repaint isolates the match.
      const q = f.q.trim().toLowerCase();
      if (q) exprs.push(['in', q, ['downcase', ['to-string', ['get', f.col]]]]);
    }
  }
  if (!exprs.length) return null;
  return (exprs.length === 1 ? exprs[0] : ['all', ...exprs]) as FilterSpecification;
}

/** A number as people here read it: lakh commas, and no more than two decimals (or two figures of a tiny one). */
export function amount(v: number): string {
  if (v !== 0 && Math.abs(v) < 0.1) return String(Number(v.toPrecision(2)));
  return v.toLocaleString('en-IN', { maximumFractionDigits: 2 });
}

// The active filter in a few words, for the "Filtered: ..." pill over the map
// once the panel closes: the first filter, then how many more.
function describeFilter(f: ActiveFilter): string {
  const col = columnLabel(f.col);
  if (f.kind === 'in') return f.values.length <= 2 ? `${col} = ${f.values.join(', ')}` : `${col}: ${f.values.length} values`;
  if (f.kind === 'range') {
    const say = (v: number) => (v > 1e11 && v < 1e13 ? new Date(v).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : amount(v));
    if (f.min != null && f.max != null) return `${col} ${say(f.min)} to ${say(f.max)}`;
    return f.min != null ? `${col} ${say(f.min)} or more` : `${col} ${say(f.max!)} or less`;
  }
  if (f.kind === 'search') return `${col} contains "${f.q.trim()}"`;
  return `${col} = ${f.v ? 'yes' : 'no'}`;
}

export function filterSummary(filters: ActiveFilter[]): string {
  if (!filters.length) return '';
  const more = filters.length - 1;
  return describeFilter(filters[0]) + (more ? ` + ${more} more` : '');
}

/** "9,386 of 9,483": the matches out of the whole layer (just the matches without a total). */
export function matchCountText(matched: number, total: number): string {
  const fmt = (n: number) => n.toLocaleString('en-IN');
  return total ? `${fmt(matched)} of ${fmt(total)}` : fmt(matched);
}
