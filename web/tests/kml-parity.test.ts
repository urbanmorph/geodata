// KML is written in two places: shared/kml.mjs (the browser's filtered export
// and the API's streamed export) and scripts/bake_extracts.py (the per-state
// extracts). Both read their name keys from shared/kml_name_keys.json, and both
// must turn shared/kml_cases.json's features into exactly its KML
// (scripts/test_shared_lists.py runs the same cases in Python).
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { kmlPlacemark, geometryToKML, NAME_KEYS } from '../../shared/kml.mjs';
import { parseWKB, wkbToText } from '../functions/lib/wkb-geojson';

const shared = (f: string) => JSON.parse(readFileSync(resolve(__dirname, '../../shared', f), 'utf8'));
const { cases } = shared('kml_cases.json') as {
  cases: { why: string; feature: { properties: Record<string, unknown> | null; geometry: unknown }; kml: string }[];
};

describe('KML: one set of name keys and cases for JS and Python', () => {
  it('the name keys are the shared list', () => {
    expect(NAME_KEYS).toEqual(shared('kml_name_keys.json'));
  });

  for (const c of cases) {
    it(c.why, () => expect(kmlPlacemark(c.feature)).toBe(c.kml));
  }

  it('a MultiPoint keeps every point (it was written with no geometry)', () => {
    const mp = { type: 'MultiPoint', coordinates: [[1, 2], [3, 4]] };
    expect(geometryToKML(mp)).toBe(
      '<MultiGeometry><Point><coordinates>1,2</coordinates></Point><Point><coordinates>3,4</coordinates></Point></MultiGeometry>');
    expect(cases.some((c) => (c.feature.geometry as { type?: string } | null)?.type === 'MultiPoint')).toBe(true);
  });

  it("the API's streamed KML of a MultiPoint (from WKB) is the same", () => {
    const u32 = (n: number) => { const b = Buffer.alloc(4); b.writeUInt32LE(n); return [...b]; };
    const f64 = (x: number) => { const b = Buffer.alloc(8); b.writeDoubleLE(x); return [...b]; };
    const point = (x: number, y: number) => [1, ...u32(1), ...f64(x), ...f64(y)];
    const buf = Uint8Array.from([1, ...u32(4), ...u32(2), ...point(1, 2), ...point(3, 4)]);
    expect([...wkbToText(buf, 'kml')].join('')).toBe(geometryToKML(parseWKB(buf)));
    expect([...wkbToText(buf, 'kml')].join('')).toContain('<Point><coordinates>3,4</coordinates></Point>');
  });
});
