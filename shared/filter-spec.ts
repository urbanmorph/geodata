// The Filter panel's filters, one type for the browser (web/src/filter-where.ts:
// DuckDB SQL and the map's in-tile repaint) and the API (`filter=` JSON,
// web/functions/lib/parquet-query.ts rowMatcher). All three match the same rows
// (web/tests/filter-parity.test.ts), as the API docs say:
//   in      the value is one of `values`: exact, case-insensitive, compared as text
//           (a number also matches the same number in a decimal column)
//   range   a number within `min` and/or `max` (inclusive)
//   search  `q` is a case-insensitive substring of the value
//   bool    the value is `v`: true/false, or its text "true"/"false" in any case
// A null never matches.
export type FilterSpec =
  | { col: string; kind: 'in'; values: Array<string | number> }
  | { col: string; kind: 'range'; min?: number; max?: number }
  | { col: string; kind: 'search'; q: string }
  | { col: string; kind: 'bool'; v: boolean };
