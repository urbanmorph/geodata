// The Filter panel's new controls (December 2026): the amount slider, exact codes, dates, More filters, labels, and
// how a filter on a column the tiles leave out is drawn.
// @vitest-environment happy-dom
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import { mountFilterPanel, yesNoFilter } from '../src/filter';
import { arrangeColumns, type ColumnStats } from '../src/filter-schema';
import { atLeast, quickPicks } from '../src/filter-bins';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { columnLabel } from '../src/column-label';
import { amount, drawKeyOf, keySQL, keysFilter, whereClause } from '../src/filter-where';

const bins = { edges: [0, 10, 100, 1000, 5000], counts: [50, 40, 8, 2] };
const cols: ColumnStats[] = [
  { name: 'barren_ha', type: 'float', distinct: 90, nullFrac: 0, min: 0, max: 5000, bins },
  { name: 'dist_lgd', type: 'int', distinct: 80, nullFrac: 0, min: 1, max: 800 },
  { name: 'createdate', type: 'int', distinct: 60, nullFrac: 0, min: 1633290093000, max: 1738242582000 },
  { name: 'state', type: 'string', distinct: 12, nullFrac: 0, topValues: Array.from({ length: 12 }, (_, i) => ({ v: `S${i}`, n: 9 })) },
  ...Array.from({ length: 40 }, (_, i): ColumnStats => ({ name: `rain_${i}_mm`, type: 'float', distinct: 99, nullFrac: 0, min: 0, max: 9 })),
];
const onActive = vi.fn();
const field = (c: string) => document.querySelector<HTMLElement>(`[data-col="${c}"]`)!;
const type = (el: HTMLInputElement, v: string) => { el.value = v; el.dispatchEvent(new Event('input')); };
const last = () => onActive.mock.lastCall![0];

beforeEach(() => {
  vi.useFakeTimers();
  onActive.mockClear();
  document.body.innerHTML = '<div id="c"></div>';
  mountFilterPanel({ id: 'x', level: 'x', source: 'S', parquet: { url: 'https://r2.example/x.parquet', bytes: 9e9 } },
    document.getElementById('c')!, arrangeColumns(cols, 100, ['state']), 100, { onClose: () => {}, onActiveFiltersChange: onActive });
});
afterEach(() => vi.useRealTimers());

describe('an amount', () => {
  it('slides to "this much or more", says how many that is, and fills the From box', () => {
    const f = field('barren_ha');
    const slider = f.querySelector<HTMLInputElement>('[type="range"]')!;
    type(slider, '2');
    expect(last()).toEqual([{ col: 'barren_ha', kind: 'range', min: 100, max: undefined }]);
    expect(f.querySelector('.filter-amount__say')!.textContent).toBe('100 or more: 10 in the whole layer');
    expect(slider.getAttribute('aria-valuetext')).toBe('100 or more');
    expect(f.querySelector<HTMLInputElement>('[type="number"]')!.value).toBe('100');
    type(slider, '0');
    expect(last()).toEqual([]);
  });
  it('takes a typed number between the steps', () => {
    type(field('barren_ha').querySelector<HTMLInputElement>('[type="number"]')!, '55');
    expect(last()[0]).toMatchObject({ min: 55 });
    expect(field('barren_ha').querySelector('.filter-amount__say')!.textContent).toBe('55 or more');
  });
  it('offers one-tap starts where the data has them', () => {
    expect(quickPicks(bins)).toEqual([{ label: 'Any', i: 0 }, { label: 'Top half', i: 1 }, { label: 'Top tenth', i: 2 }]);
    expect(quickPicks({ edges: [0, 1, 2], counts: [99, 1] })).toEqual([{ label: 'Any', i: 0 }]);
    expect(atLeast(bins, 1)).toBe(50);
  });
  it('reads as people here write numbers', () => {
    expect([amount(3839479.333), amount(0.00123), amount(0)]).toEqual(['38,39,479.33', '0.0012', '0']);
  });
});

describe('codes, dates and long lists', () => {
  it('a code is matched exactly, a few at a time', () => {
    (document.querySelector('.filter-more') as HTMLDetailsElement).open = true;
    document.querySelector('.filter-more')!.dispatchEvent(new Event('toggle'));
    type(field('dist_lgd').querySelector('input')!, '525, 526');
    expect(last()).toEqual([{ col: 'dist_lgd', kind: 'in', values: [525, 526] }]);
  });
  it('a date is a date box, to the end of the day', () => {
    const [, to] = field('createdate').querySelectorAll<HTMLInputElement>('[type="date"]');
    expect(to.max).toBe('2025-01-30');
    Object.defineProperty(to, 'valueAsNumber', { value: Date.UTC(2024, 0, 31) });
    to.dispatchEvent(new Event('input'));
    expect(last()[0].max).toBe(Date.UTC(2024, 0, 31, 23, 59, 59, 999));
  });
  it('eight chips, then the rest on a tap', () => {
    const chips = () => [...field('state').querySelectorAll<HTMLElement>('.filter-chip:not(.filter-chip--more)')].filter((c) => !c.hidden).length;
    expect(chips()).toBe(8);
    field('state').querySelector<HTMLButtonElement>('.filter-chip--more')!.click();
    expect(chips()).toBe(12);
  });
  it('More filters draws nothing until opened, then thirty, and finds any by name', () => {
    const more = document.querySelector('.filter-more') as HTMLDetailsElement;
    expect(more.textContent).toContain('More filters (40)');
    expect(more.querySelectorAll('.filter-panel__field')).toHaveLength(0);
    more.open = true;
    more.dispatchEvent(new Event('toggle'));
    expect(more.querySelectorAll('.filter-panel__field')).toHaveLength(30);
    expect(more.querySelector('.filter-more__note')!.textContent).toBe('10 more. Type part of a name to find one.');
    type(more.querySelector<HTMLInputElement>('[aria-label="Find a column"]')!, 'rain 39');
    expect(field('rain_39_mm').hidden).toBe(false);
    expect([...more.querySelectorAll<HTMLElement>('.filter-panel__field')].filter((f) => !f.hidden)).toHaveLength(1);
  });
});

describe('Yes and No', () => {
  it("are asked in the data's own words (airports' yes and no matched nothing)", () => {
    const c = (type: ColumnStats['type'], a: string | number, b: string | number): ColumnStats => ({ name: 'x', type, distinct: 2, nullFrac: 0, topValues: [{ v: a, n: 1 }, { v: b, n: 1 }] });
    expect(yesNoFilter(c('string', 'no', 'yes'), true)).toEqual({ col: 'x', kind: 'in', values: ['yes'] });
    expect(yesNoFilter(c('int', 1, 0), false)).toEqual({ col: 'x', kind: 'in', values: [0] });
    expect(yesNoFilter({ name: 'x', type: 'bool', distinct: 2, nullFrac: 0 }, false)).toEqual({ col: 'x', kind: 'bool', v: false });
  });
  it('a search box works on a column that is not text', () => {
    expect(whereClause([{ col: 'begin', kind: 'search', q: '2019' }])).toContain('CAST("begin" AS VARCHAR) ILIKE');
  });
});

describe('labels', () => {
  it('reads a column name as a person would, and leaves one written for people alone', () => {
    expect(['cropping_intensity_index', 'one_ha', 'mapped_pct', 'dtname', 'dist_lgd', 'KGISWardName', 'Chloride (mg/L)', 'Shape', 'ha'].map(columnLabel))
      .toEqual(['Cropping intensity index', 'One (hectares)', 'Mapped (%)', 'District', 'District code (LGD)', 'Kgisward name', 'Chloride (mg/L)', 'Shape', 'Ha']);
  });
});

describe('the water bodies census', () => {
  // The film on /challenge sends people to this map: its column names meant nothing to a newcomer (29 Dec 2026).
  it('asks in plain words', () => {
    expect(['ref_water_body_in_use_id_name', 'scheme_status_reason_name', 'ref_water_body_type_id_name', 'water_body_ownership_name',
      'ref_selection_id_water_body_encroached_name'].map(columnLabel))
      .toEqual(['In use', 'Why not in use', 'Type of water body', 'Owned by', 'Encroached']);
  });
  it('has no column left that starts with "Ref" or ends with "ID name"', () => {
    const stats = JSON.parse(readFileSync(resolve(__dirname, '../public/api-data/filter-stats/wbc1_water_bodies.json'), 'utf8'));
    expect(stats.columns.map((c: { name: string }) => columnLabel(c.name)).filter((l: string) => /^Ref\b|\bID\d? name/i.test(l))).toEqual([]);
  });
});

describe('a filter on a column the tiles leave out', () => {
  const c = (name: string, distinct: number, over = {}): ColumnStats => ({ name, type: 'string', distinct, nullFrac: 0, ...over });
  it('is drawn by a tile column that tells the features apart', () => {
    const all = [c('state', 36), c('code', 990, { type: 'int' }), c('name', 1000), c('area', 1000, { type: 'float' })];
    expect(drawKeyOf(all, 1000, new Set(['state', 'code', 'area']))).toEqual({ cols: ['code'], sure: true });
    expect(keysFilter(['code'], ['1', '2'])).toEqual(['match', ['to-string', ['get', 'code']], ['1', '2'], true, false]);
  });
  it('or by a few together, which are checked first; never by an area', () => {
    const all = [c('block', 900), c('district', 300), c('state', 36), c('area', 1000, { type: 'float' })];
    expect(drawKeyOf(all, 1000, new Set(['state', 'district', 'block', 'area']))).toEqual({ cols: ['block', 'district', 'state'], sure: false });
    expect(drawKeyOf(all, 1000, new Set(['state', 'area']))).toBeNull();
    expect(drawKeyOf(all, 1000, null)).toBeNull();
    expect(keySQL(['block', 'state'])).toBe(`coalesce(CAST("block" AS VARCHAR), '') || '|' || coalesce(CAST("state" AS VARCHAR), '')`);
    expect(keysFilter(['a', 'b'], ['1|2'])).toEqual(['match', ['concat', ['to-string', ['get', 'a']], '|', ['to-string', ['get', 'b']]], ['1|2'], true, false]);
  });
});
