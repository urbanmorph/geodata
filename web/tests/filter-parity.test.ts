// One filter, one answer (audit 2026-12-12, Tier 3): the Filter panel's filters
// (shared/filter-spec.ts) run in three places: DuckDB in the browser for small
// layers (whereClause), the API for large ones (rowMatcher), and the map's
// in-tile repaint (buildMaplibreFilter). The same filter must pick the same rows
// in all three, matching as the API docs say: `in` exact and case-insensitive,
// `search` a case-insensitive substring, `range` numeric bounds, `bool` the
// value true or false (or its text "true"/"false", any case). Nulls never match.
import { describe, it, expect, beforeAll, afterAll } from 'vitest';
import { createRequire } from 'node:module';
import { featureFilter } from '@maplibre/maplibre-gl-style-spec';
import { whereClause, buildMaplibreFilter } from '../src/filter-where';
import { rowMatcher } from '../functions/lib/parquet-query';
import type { FilterSpec } from '../../shared/filter-spec';

type Row = { id: number; name: string | null; code: number | null; score: number | null; flag: boolean | null; flag_s: string | null };
const ROWS: Row[] = [
  { id: 1, name: 'Karnataka', code: 29, score: 5, flag: true, flag_s: 'true' },
  { id: 2, name: 'KARNATAKA', code: 29, score: 5.5, flag: false, flag_s: 'False' },
  { id: 3, name: 'kerala', code: 32, score: 0, flag: null, flag_s: 'TRUE' },
  { id: 4, name: 'Tamil Nadu', code: 33, score: null, flag: true, flag_s: null },
  { id: 5, name: null, code: null, score: 12.25, flag: false, flag_s: 'yes' },
  { id: 6, name: '50% off_sale', code: 5, score: 5, flag: true, flag_s: 'false' },
];

const FILTERS: Record<string, FilterSpec[]> = {
  'in, other case': [{ col: 'name', kind: 'in', values: ['karnataka'] }],
  'in, several values and cases': [{ col: 'name', kind: 'in', values: ['KERALA', 'tamil nadu'] }],
  'in, numbers on an integer column': [{ col: 'code', kind: 'in', values: [29, 33] }],
  'in, numbers on a decimal column': [{ col: 'score', kind: 'in', values: [5, 12.25] }],
  'in, a number given as text': [{ col: 'code', kind: 'in', values: ['32'] }],
  'range, both ends': [{ col: 'score', kind: 'range', min: 1, max: 6 }],
  'range, min only': [{ col: 'code', kind: 'range', min: 30 }],
  'search, case-insensitive substring': [{ col: 'name', kind: 'search', q: 'KAR' }],
  'search, % and _ taken literally': [{ col: 'name', kind: 'search', q: '0% off_' }],
  'bool true on a boolean column': [{ col: 'flag', kind: 'bool', v: true }],
  'bool false on a boolean column': [{ col: 'flag', kind: 'bool', v: false }],
  'bool true on a text column': [{ col: 'flag_s', kind: 'bool', v: true }],
  'bool false on a text column': [{ col: 'flag_s', kind: 'bool', v: false }],
  'two filters, all must match': [{ col: 'name', kind: 'in', values: ['karnataka'] }, { col: 'flag', kind: 'bool', v: true }],
};

const require = createRequire(import.meta.url);
// eslint-disable-next-line @typescript-eslint/no-explicit-any
let db: any; let conn: any;

beforeAll(async () => {
  const duck = require('@duckdb/duckdb-wasm/dist/duckdb-node-blocking.cjs');
  const dist = require.resolve('@duckdb/duckdb-wasm/dist/duckdb-node-blocking.cjs').replace(/duckdb-node-blocking\.cjs$/, '');
  db = await duck.createDuckDB({
    mvp: { mainModule: `${dist}duckdb-mvp.wasm`, mainWorker: `${dist}duckdb-node-mvp.worker.cjs` },
    eh: { mainModule: `${dist}duckdb-eh.wasm`, mainWorker: `${dist}duckdb-node-eh.worker.cjs` },
  }, new duck.VoidLogger(), duck.NODE_RUNTIME);
  await db.instantiate();
  conn = db.connect();
  const lit = (v: unknown) => (v === null ? 'NULL' : typeof v === 'string' ? `'${v.replace(/'/g, "''")}'` : String(v));
  conn.query('CREATE TABLE t (id INTEGER, name VARCHAR, code INTEGER, score DOUBLE, flag BOOLEAN, flag_s VARCHAR)');
  conn.query(`INSERT INTO t VALUES ${ROWS.map((r) => `(${[r.id, r.name, r.code, r.score, r.flag, r.flag_s].map(lit).join(', ')})`).join(', ')}`);
});
afterAll(() => { conn?.close(); db?.terminate?.(); });

const browserIds = (f: FilterSpec[]) => {
  const where = whereClause(f);
  return conn.query(`SELECT id FROM t${where ? ` WHERE ${where}` : ''} ORDER BY id`).toArray().map((r: { id: number }) => Number(r.id));
};
const serverIds = (f: FilterSpec[]) => ROWS.filter(rowMatcher([], f)).map((r) => r.id);
const mapIds = (f: FilterSpec[]) => {
  const spec = buildMaplibreFilter(f);
  const test = featureFilter(spec ?? true);
  // Tiles drop null properties, as tippecanoe writes them.
  const props = (r: Row) => Object.fromEntries(Object.entries(r).filter(([, v]) => v !== null));
  return ROWS.filter((r) => test.filter({ zoom: 0 } as never, { type: 1, properties: props(r) } as never)).map((r) => r.id);
};

describe('the browser, the API and the map pick the same rows', () => {
  for (const [name, f] of Object.entries(FILTERS)) {
    it(name, () => {
      const server = serverIds(f);
      expect(server.length, 'the case picks something').toBeGreaterThan(0);
      expect(browserIds(f)).toEqual(server);
      expect(mapIds(f)).toEqual(server);
    });
  }

  it('matches as documented', () => {
    expect(serverIds(FILTERS['in, other case'])).toEqual([1, 2]);
    expect(serverIds(FILTERS['bool true on a text column'])).toEqual([1, 3]);
    expect(serverIds(FILTERS['bool false on a text column'])).toEqual([2, 6]);
    expect(serverIds(FILTERS['in, numbers on a decimal column'])).toEqual([1, 5, 6]);
  });
});
