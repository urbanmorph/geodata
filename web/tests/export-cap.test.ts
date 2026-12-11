// The export caps are said once (shared/large-load.mjs exportCapMessage): the
// Filter panel says exactly what the API's 400 says (audit 2026-12-12, Tier 3).
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import {
  exportCapMessage, FILTER_EXPORT_MAX_ROWS, FILTER_EXPORT_MAX_BYTES, FILTER_EXPORT_MAX_SHAPE_BYTES,
} from '../../shared/large-load.mjs';
import { overCapMessage } from '../src/filter';
import { exportRows } from '../functions/lib/parquet-export';

const MB = 1024 * 1024;
const instead = 'Narrow the filter, or download the whole layer from its files.';

describe('exportCapMessage', () => {
  it('rows, then bytes, then shapes (GeoJSON and KML only); null under every cap', () => {
    expect(exportCapMessage({ n: 60_000, bytes: 0, fmt: 'csv', instead }))
      .toBe(`60,000 rows match: more than this export's ${FILTER_EXPORT_MAX_ROWS.toLocaleString('en-IN')}. ${instead}`);
    expect(exportCapMessage({ n: 10, bytes: FILTER_EXPORT_MAX_BYTES + 5 * MB, fmt: 'kml', instead }))
      .toBe(`10 rows match, an estimated 105 MB as KML: more than this export's 100 MB. ${instead}`);
    expect(exportCapMessage({ n: 1, bytes: 1, fmt: 'geojson', shapeBytes: FILTER_EXPORT_MAX_SHAPE_BYTES + 1, instead }))
      .toBe(`1 row matches, spread over too much of this layer to export their shapes in one go. ${instead} Or export CSV (each row with its centre point).`);
    expect(exportCapMessage({ n: 1, bytes: 1, fmt: 'csv', shapeBytes: FILTER_EXPORT_MAX_SHAPE_BYTES + 1, instead })).toBeNull();
    expect(exportCapMessage({ n: 10, bytes: 10, fmt: 'geojson', instead })).toBeNull();
  });

  it('the panel says what the shared message says', () => {
    const active = [{ col: 'a', kind: 'in' as const, values: ['x', 'y'] }];
    expect(overCapMessage(60_000, 0, 'csv', active, false)).toBe(exportCapMessage({ n: 60_000, bytes: 0, fmt: 'csv', instead }));
  });

  it("the API's 400 says what the shared message says", async () => {
    const buf = readFileSync(new URL('./fixtures/filter-export.parquet', import.meta.url));
    const file = {
      byteLength: buf.byteLength,
      slice: (s: number, e?: number) => buf.buffer.slice(buf.byteOffset + s, buf.byteOffset + (e ?? buf.byteLength)),
    };
    const filters = [{ col: 'state', kind: 'in' as const, values: ['KA'] }];
    await expect(exportRows(file, { filters, format: 'geojson', maxRows: 5, tooManyHint: 'download the whole layer from its files' }))
      .rejects.toThrow(exportCapMessage({ n: 10, bytes: 0, fmt: 'geojson', instead, maxRows: 5 })!);
  });
});
