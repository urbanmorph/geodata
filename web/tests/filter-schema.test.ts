import { describe, it, expect } from 'vitest';
import {
  pickAffordance,
  arrangeColumns,
  type ColumnStats,
} from '../src/filter-schema';

function col(overrides: Partial<ColumnStats> = {}): ColumnStats {
  return {
    name: 'col',
    type: 'string',
    distinct: 10,
    nullFrac: 0,
    ...overrides,
  };
}

describe('pickAffordance — drops', () => {
  it('drops geometry type', () => {
    expect(pickAffordance(col({ type: 'geometry' }), 100).kind).toBe('drop');
  });

  it('drops blob type', () => {
    expect(pickAffordance(col({ type: 'blob' }), 100).kind).toBe('drop');
  });

  it('drops columns named like geometry (geom, geometry, shape, wkb, wkt)', () => {
    for (const name of ['geom', 'geometry', 'shape', 'wkb', 'wkt', 'WKB']) {
      expect(pickAffordance(col({ name, type: 'string' }), 100).kind).toBe('drop');
    }
  });

  it('drops distinct=1 (all-same column)', () => {
    expect(pickAffordance(col({ distinct: 1 }), 100)).toMatchObject({
      kind: 'drop',
      reason: 'all-same',
    });
  });

  it('drops mostly-null columns (>95%)', () => {
    expect(pickAffordance(col({ nullFrac: 0.97 }), 100).kind).toBe('drop');
  });

  it('drops id-named columns (id, fid, objectid, gid, uuid, hash, geohash)', () => {
    for (const name of ['id', 'fid', 'OBJECTID', 'gid', 'uuid', 'hash', 'geohash']) {
      expect(pickAffordance(col({ name }), 1000).kind).toBe('drop');
    }
  });

  it('drops underscore-prefixed internal columns', () => {
    for (const name of ['_VERSION', '_CHANGESET', '_USER', '_UID', '_TIMESTAMP', '_id']) {
      expect(pickAffordance(col({ name }), 100).kind).toBe('drop');
    }
  });

  it('drops auto-increment IDs (OGC_FID, FID, InPoly_FID, orig_fid)', () => {
    for (const name of ['OGC_FID', 'FID', 'InPoly_FID', 'orig_fid']) {
      expect(pickAffordance(col({ name, type: 'int', distinct: 100 }), 100).kind).toBe('drop');
    }
  });

  it('drops near-constant numeric columns (e.g., tessellate=-1, extrude=0)', () => {
    const c = col({ name: 'tessellate', distinct: 1, topValues: [{ v: -1, n: 100 }] });
    expect(pickAffordance(c, 100).kind).toBe('drop'); // distinct=1 → all-same

    const c2 = col({ name: 'extrude', distinct: 2, topValues: [{ v: 0, n: 90 }, { v: -1, n: 10 }] });
    expect(pickAffordance(c2, 100).kind).toBe('drop'); // near-constant numeric
  });

  it('drops per-row floats (computed geometry stats like shape_area, shape_length)', () => {
    const c = col({ name: 'Shape_Area', type: 'float', distinct: 98, nullFrac: 0 });
    expect(pickAffordance(c, 100).kind).toBe('drop'); // 98/100 unique → per-row float
  });

  it('keeps low-cardinality floats as facet (not dropped)', () => {
    const c = col({ name: 'area_sqkm', type: 'float', distinct: 20, min: 0.2, max: 12.4 });
    expect(pickAffordance(c, 1000).kind).not.toBe('drop');
  });

  it('drops *_id columns (foreign keys / row keys)', () => {
    // Wider code/name collapsing — stcode11, state_lgd, etc. — is handled at
    // build time by the column-equivalence detection (see
    // scripts/build_filter_stats.py); the resulting non-canonical members are
    // filtered out in map.ts. The affordance picker only handles obvious
    // id-suffixed columns that don't depend on data inspection.
    for (const name of ['foo_id', 'parent_id', 'OBJECTID', 'fid']) {
      expect(pickAffordance(col({ name }), 1000).kind).toBe('drop');
    }
  });

  it('drops a row number, 1 to the last row', () => {
    expect(pickAffordance(col({ name: 'row', type: 'int', distinct: 1000, min: 1, max: 1000 }), 1000).kind).toBe('drop');
  });

  it('keeps high-uniqueness STRING columns — they are the search target', () => {
    expect(
      pickAffordance(
        col({ name: 'village_name', type: 'string', distinct: 950 }),
        1000,
      ).kind,
    ).not.toBe('drop');
  });

  it('keeps high-uniqueness columns on tiny tables (BDA_jurisdiction-style)', () => {
    expect(
      pickAffordance(col({ name: 'name', type: 'string', distinct: 5 }), 5).kind,
    ).not.toBe('drop');
  });
});

describe('pickAffordance — boolean', () => {
  it('picks boolean for type=bool', () => {
    expect(pickAffordance(col({ type: 'bool', distinct: 2 }), 100).kind).toBe('boolean');
  });

  it('picks boolean for distinct=2 with {0,1} values', () => {
    expect(
      pickAffordance(
        col({
          type: 'int',
          distinct: 2,
          topValues: [{ v: 0, n: 50 }, { v: 1, n: 50 }],
        }),
        100,
      ).kind,
    ).toBe('boolean');
  });

  it('picks boolean for distinct=2 with {true,false} values', () => {
    expect(
      pickAffordance(
        col({
          type: 'string',
          distinct: 2,
          topValues: [{ v: 'true', n: 50 }, { v: 'false', n: 50 }],
        }),
        100,
      ).kind,
    ).toBe('boolean');
  });

  it('picks boolean for distinct=2 with {yes,no} values (case-insensitive)', () => {
    expect(
      pickAffordance(
        col({
          type: 'string',
          distinct: 2,
          topValues: [{ v: 'Yes', n: 50 }, { v: 'NO', n: 50 }],
        }),
        100,
      ).kind,
    ).toBe('boolean');
  });

  it('keeps distinct=2 with non-bool values as a facet (e.g. zone names)', () => {
    expect(
      pickAffordance(
        col({
          type: 'string',
          distinct: 2,
          topValues: [{ v: 'Royapuram', n: 50 }, { v: 'Adyar', n: 50 }],
        }),
        100,
      ).kind,
    ).toBe('facet');
  });
});

describe('pickAffordance — categorical', () => {
  it('picks facet for string distinct=10', () => {
    expect(pickAffordance(col({ type: 'string', distinct: 10 }), 1000).kind).toBe('facet');
  });

  it('picks facet for low-cardinality numeric (zone numbers 1–6)', () => {
    expect(
      pickAffordance(col({ name: 'zone', type: 'int', distinct: 6 }), 200).kind,
    ).toBe('facet');
  });

  it('picks search for string distinct=200 (mid-cardinality)', () => {
    const a = pickAffordance(col({ type: 'string', distinct: 200 }), 1000);
    expect(a.kind).toBe('search');
  });

  it('picks search for string distinct=5000 (high-cardinality)', () => {
    expect(pickAffordance(col({ type: 'string', distinct: 5000 }), 10000).kind).toBe('search');
  });

  it('attaches topValues to a facet affordance', () => {
    const a = pickAffordance(
      col({
        type: 'string',
        distinct: 3,
        topValues: [{ v: 'A', n: 5 }, { v: 'B', n: 3 }, { v: 'C', n: 2 }],
      }),
      10,
    );
    expect(a.kind).toBe('facet');
    if (a.kind === 'facet') expect(a.values).toHaveLength(3);
  });
});

describe('pickAffordance — numeric range', () => {
  it('picks range for float with moderate cardinality and min/max', () => {
    const a = pickAffordance(
      col({ name: 'elevation', type: 'float', distinct: 200, min: 0.2, max: 12.4 }),
      1000,
    );
    expect(a).toMatchObject({ kind: 'range', min: 0.2, max: 12.4 });
  });

  it('falls back to facet/search when numeric lacks min/max', () => {
    const a = pickAffordance(
      col({ name: 'val', type: 'int', distinct: 200 }),
      1000,
    );
    expect(a.kind).toBe('search');
  });
});

describe('pickAffordance — codes, dates, amounts (owner\'s audit, 2026-12-22)', () => {
  const num = (name: string, over: Partial<ColumnStats> = {}) => pickAffordance(col({ name, type: 'int', distinct: 700, min: 1, max: 9000, ...over }), 7000).kind;
  it('a code is matched, never a range', () => {
    for (const n of ['dist_lgd', 'dist_lgd_now', 'vil_lgd', 'gp_code', 'ac_no', 'dtcode11', 'LGD_st', 'District LGD Code', 'b_pan_code', 'KGISWardNo', 'Ward No.', 'census_2011']) expect(num(n), n).toBe('code');
  });
  it('a word that only looks like one is not', () => {
    for (const n of ['lgd_status', 'lgd_name', 'barcoded_area', 'volcano', 'total']) expect(num(n), n).not.toBe('code');
  });
  it('a position or a phone number gets no control', () => {
    for (const n of ['latitude', 'longitude_dd', 'lat', 'xcoord', 'police_station_phone_no', 'Mobile_Number']) expect(num(n), n).toBe('drop');
  });
  it('a time in milliseconds is a date', () => {
    expect(num('createdate', { min: 1633290093000, max: 1738242582000 })).toBe('date');
    expect(num('budget_rs', { min: 1633290093000, max: 1738242582000 })).toBe('range');
  });
  it('an amount that differs on every row is still an amount', () => {
    expect(pickAffordance(col({ name: 'barren_ha', type: 'float', distinct: 7100, min: 0, max: 3839479 }), 7146).kind).toBe('range');
    expect(pickAffordance(col({ name: 'TotalPop', type: 'int', distinct: 250, min: 9000, max: 88000 }), 250).kind).toBe('range');
  });
});

describe('arrangeColumns: names, groups, amounts, then the rest', () => {
  const cols = [
    col({ name: 'sr', type: 'int', distinct: 7146, min: 1, max: 7146 }), col({ name: 'dist_lgd', type: 'int', distinct: 767, min: 1, max: 800 }),
    col({ name: 'state', distinct: 36 }), col({ name: 'district', distinct: 779 }), col({ name: 'block_name', distinct: 6826 }),
    col({ name: 'source', distinct: 2 }), ...['a_ha', 'b_ha', 'c_ha', 'd_ha'].map((name) => col({ name, type: 'float', distinct: 7000, min: 0, max: 9 })),
  ];
  const names = (l: ColumnStats[]) => l.map((c) => c.name);
  it('puts each in its place and drops nothing it has a control for', () => {
    const p = arrangeColumns(cols, 7146, ['block_name', 'district', 'state']);
    expect(names(p.find)).toEqual(['block_name', 'district']);
    expect(names(p.groups)).toEqual(['state']);
    expect(names(p.amounts)).toEqual(['a_ha', 'b_ha', 'c_ha']);
    expect(names(p.more)).toEqual(['dist_lgd', 'source', 'd_ha']);
  });
  it('shows first the amount the map is coloured by, then others it can draw', () => {
    expect(names(arrangeColumns(cols, 7146, [], ['d_ha', 'state', 'c_ha']).amounts)).toEqual(['d_ha', 'c_ha', 'a_ha']);
  });
  it('shows a code first when the layer is known by it', () => {
    expect(names(arrangeColumns(cols, 7146, ['dist_lgd']).find)).toEqual(['dist_lgd']);
  });
  it('never opens empty when there is something to filter by', () => {
    expect(names(arrangeColumns([col({ name: 'descr', distinct: 94 })], 400).find)).toEqual(['descr']);
  });
});

describe('pickAffordance — bake bbox columns', () => {
  // Every nearby-baked parquet carries flat xmin/ymin/xmax/ymax for row-group
  // pruning. As range sliders they crowded real filters (Overture's
  // basic_category) out of the capped panel.
  it.each(['xmin', 'ymin', 'xmax', 'ymax'])('drops %s', (name) => {
    const col = { name, type: 'float' as const, distinct: 1000, nullFrac: 0, min: 68, max: 97 };
    expect(pickAffordance(col, 1_000_000)).toEqual({ kind: 'drop', reason: 'bbox column' });
  });
});
