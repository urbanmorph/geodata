/** Graded by amount: `breaks`, in `unit`. */
export interface GradedSpec {
  column: string;
  label: string;
  unit: string;
  breaks: number[];
  classes?: undefined;
}
/** Coloured by kind, the kind drawn on top first; one with no colour is hatched. */
export interface KindSpec {
  column: string;
  label: string;
  classes: { value: string; label?: string; color?: string }[];
  unit?: undefined;
  breaks?: undefined;
}
export type ChoroplethSpec = GradedSpec | KindSpec;
type Colours = Pick<GradedSpec, 'column' | 'breaks'> | Pick<KindSpec, 'column' | 'classes'>;
// MapLibre expressions are plain JSON arrays.
type Expr = unknown[];
export declare const CHOROPLETH_RAMP: readonly string[];
export declare const NO_DATA_HATCH: string;
export declare function rampFor(n: number): string[];
export declare function fmtLegendNumber(n: number): string;
export declare function fillColorExpr(spec: Colours): Expr;
export declare const NOT_KNOWN_HATCH: string;
export declare function kindLineExpr(spec: Pick<KindSpec, 'column' | 'classes'>, other: string): Expr;
export declare function sortKeyExpr(spec: Colours): Expr | undefined;
export declare function noDataFilter(spec: { column: string; classes?: KindSpec['classes'] }): Expr;
export declare function combineFilters<T>(base: T | null | undefined, user: T | null | undefined): T | ['all', T, T] | null;
export declare function legendHtml(spec: ChoroplethSpec, unitNoun?: string): string;
export declare function hatchPixels(size?: number, color?: string): { width: number; height: number; data: Uint8Array };
