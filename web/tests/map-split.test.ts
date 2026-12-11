// The map page split (audit 2026-12-12 S1, B3): the pure pieces pulled out of
// map.ts on the way, and the Filter column load that retries after a failure.
import { describe, it, expect, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { memoFound } from '../src/memo-retry';
import { containsBounds, isPointSized, snapToIndiaIfLarge } from '../src/map-bounds';
import { INDIA_BBOX } from '../src/india-bbox';
import { maxPadding } from '../src/map-padding';
import { columnsFromBaked } from '../src/filter-schema';
import { popupFeatureId } from '../src/popup-value';
import { flashLabel } from '../src/util';

const src = (f: string) => readFileSync(resolve(__dirname, '..', f), 'utf8');

describe('B3: memoFound (the Filter panel columns)', () => {
  it('a failed load is forgotten, so the next press tries again', async () => {
    const load = vi.fn()
      .mockRejectedValueOnce(new Error('probe failed'))
      .mockResolvedValue({ columns: ['a'] });
    const onError = vi.fn();
    const get = memoFound(load, onError);
    expect(await get()).toBeNull();
    expect(onError).toHaveBeenCalledTimes(1);
    expect(await get()).toEqual({ columns: ['a'] });
    expect(load).toHaveBeenCalledTimes(2);
  });
  it('a load that found nothing is forgotten too, without an error', async () => {
    const load = vi.fn().mockResolvedValueOnce(null).mockResolvedValue(7);
    const onError = vi.fn();
    const get = memoFound(load, onError);
    expect(await get()).toBeNull();
    expect(await get()).toBe(7);
    expect(onError).not.toHaveBeenCalled();
  });
  it('a found result is kept and shared: one load', async () => {
    const load = vi.fn(async () => 1);
    const get = memoFound(load);
    expect(await Promise.all([get(), get()])).toEqual([1, 1]);
    expect(await get()).toBe(1);
    expect(load).toHaveBeenCalledTimes(1);
  });
  it('the Filter button reads its columns through memoFound', () => {
    expect(src('src/map-filter-ui.ts')).toMatch(/memoFound\(\s*\(\) => loadFilterColumns\(layer, signal\)/);
    expect(src('src/map-filter-ui.ts')).not.toMatch(/columnsPromise \?\?=/);
  });
});

describe('map bounds', () => {
  it('a layer covering most of India frames India', () => {
    expect(snapToIndiaIfLarge([68, 6, 97, 37])).toBe(INDIA_BBOX);
    expect(snapToIndiaIfLarge([77, 12, 78, 13])).toEqual([77, 12, 78, 13]);
  });
  it('containsBounds: the view holds the whole layer', () => {
    expect(containsBounds([60, 0, 100, 40], [68, 6, 98, 38])).toBe(true);
    expect(containsBounds([70, 0, 100, 40], [68, 6, 98, 38])).toBe(false);
  });
  it('isPointSized: a bbox of next to no extent', () => {
    expect(isPointSized([77, 12, 77.00001, 12.00001])).toBe(true);
    expect(isPointSized([77, 12, 77.1, 12])).toBe(false);
  });
});

describe('maxPadding', () => {
  it('takes the larger of each side', () => {
    expect(maxPadding({ top: 60, bottom: 20, left: 20, right: 20 }, { top: 20, bottom: 20, left: 20, right: 300 }))
      .toEqual({ top: 60, bottom: 20, left: 20, right: 300 });
  });
});

describe('columnsFromBaked', () => {
  const baked = {
    row_count: 10,
    columns: [
      { name: 'stname', type: 'string' as const, distinct: 3, null_frac: 0, top_values: [{ v: 'Goa', n: 4 }] },
      { name: 'stcode', type: 'int' as const, distinct: 3, null_frac: 0.1, min: 1, max: 3 },
      { name: 'area', type: 'float' as const, distinct: 10, null_frac: 0 },
    ],
    column_groups: [{ canonical: 'stname', members: ['stname', 'stcode'] }],
  };
  it('renames the baked fields and keeps only the canonical column of a group', () => {
    expect(columnsFromBaked(baked)).toEqual([
      { name: 'stname', type: 'string', distinct: 3, nullFrac: 0, min: undefined, max: undefined, topValues: [{ v: 'Goa', n: 4 }] },
      { name: 'area', type: 'float', distinct: 10, nullFrac: 0, min: undefined, max: undefined, topValues: undefined },
    ]);
  });
});

describe('popupFeatureId', () => {
  it('prefers the feature id, then the known id properties, then the properties', () => {
    expect(popupFeatureId({ id: 4, properties: { OBJECTID: 9 } })).toBe(4);
    expect(popupFeatureId({ properties: { objectid: 9 } })).toBe(9);
    expect(popupFeatureId({ properties: { vil_lgd: 'v' } })).toBe('v');
    expect(popupFeatureId({ properties: { name: 'x' } })).toBe('{"name":"x"}');
    expect(popupFeatureId({ properties: null })).toBe('{}');
  });
});

describe('flashLabel', () => {
  it('shows a text, then puts the old one back', () => {
    vi.useFakeTimers();
    const el = { textContent: 'Copy' as string | null };
    flashLabel(el, 'Copied', 1400);
    expect(el.textContent).toBe('Copied');
    vi.advanceTimersByTime(1400);
    expect(el.textContent).toBe('Copy');
    vi.useRealTimers();
  });
  it('can restore a label read earlier (before a "Rendering..." step)', () => {
    vi.useFakeTimers();
    const el = { textContent: 'Rendering' as string | null };
    flashLabel(el, 'Saved', 1400, 'Export');
    vi.advanceTimersByTime(1400);
    expect(el.textContent).toBe('Export');
    vi.useRealTimers();
  });
});
