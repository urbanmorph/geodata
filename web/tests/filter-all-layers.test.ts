// The Filter panel over every layer's real columns (owner's audit, 2026-12-22: 67 layers hid their name columns,
// codes were offered as ranges, 1,544 columns could not be reached). Reads the baked stats the panel reads.
import { describe, it, expect } from 'vitest';
import { existsSync, readFileSync } from 'node:fs';
import { arrangeColumns, columnsFromBaked, pickAffordance, type ColumnStats } from '../src/filter-schema';

const ROOT = new URL('../../', import.meta.url);
const json = (p: string) => JSON.parse(readFileSync(new URL(p, ROOT), 'utf8'));
const specs = json('scripts/layer_search.json') as Record<string, { name?: string | string[]; context?: (string | string[])[]; also?: (string | string[])[] }>;
const layers = (json('catalog.json').layers as { id: string }[]).flatMap(({ id }) => {
  const p = `web/public/api-data/filter-stats/${id}.json`;
  if (!existsSync(new URL(p, ROOT))) return [];
  const baked = json(p);
  const s = specs[id] ?? {};
  const names = [s.name ?? [], ...(s.context ?? []), ...(s.also ?? [])].flat();
  const cols: ColumnStats[] = columnsFromBaked(baked);
  return [{ id, cols, rows: baked.row_count as number, names, panel: arrangeColumns(cols, baked.row_count, names) }];
});
const kind = (c: ColumnStats, rows: number) => pickAffordance(c, rows).kind;

describe('the filter panel on every layer', () => {
  it('reads every curated layer', () => expect(layers.length).toBeGreaterThan(200));

  it('reaches every column it has a control for, once', () => {
    for (const l of layers) {
      const usable = l.cols.filter((c) => kind(c, l.rows) !== 'drop').map((c) => c.name).sort();
      expect(Object.values(l.panel).flat().map((c) => c.name).sort(), l.id).toEqual(usable);
    }
  });

  it('offers no code, position or date as a range of amounts', () => {
    const bad = layers.flatMap((l) => l.cols.filter((c) => kind(c, l.rows) === 'range'
      && /code|(^|_)lgd($|_)|pincode|^(lat|lon|x|y)$|latitude|longitude|createdate/i.test(c.name)).map((c) => `${l.id}.${c.name}`));
    expect(bad).toEqual([]);
  });

  it('puts the name of a place first wherever the data has one to search', () => {
    const hidden = layers.filter((l) => l.names.some((n) => l.cols.some((c) => c.name === n && ['search', 'code'].includes(kind(c, l.rows)))) && !l.panel.find.length);
    expect(hidden.map((l) => l.id)).toEqual([]);
  });

  it('opens on a filter, not on an empty panel', () => {
    const empty = layers.filter((l) => !l.panel.find.length && !l.panel.groups.length && !l.panel.amounts.length && l.panel.more.length);
    expect(empty.map((l) => l.id)).toEqual([]);
  });

  it('has a control on every layer but those with nothing to tell their features apart', () => {
    const none = layers.filter((l) => !Object.values(l.panel).flat().length).map((l) => l.id);
    expect(none.sort()).toEqual(['bda_jurisdiction', 'india_boundary', 'ndem_floods_1998_2022']);
  });
});
