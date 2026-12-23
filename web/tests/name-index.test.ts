// The search box on every map page: reading a layer's name index and choosing what a search means.
import { describe, it, expect, vi } from 'vitest';
import { gzipSync } from 'node:zlib';
import { openNameIndex, readings, type NameIndex } from '../src/name-index';

type Entry = [string, number, string, string, ...(number | string)[]];
function pack(rows: Entry[], perBlock: number) {
  const sorted = [...rows].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] - b[1]));
  const keys: string[] = [];
  const parts: Buffer[] = [];
  for (let i = 0; i < sorted.length; i += perBlock) {
    keys.push(sorted[i][0]);
    parts.push(gzipSync(JSON.stringify(sorted.slice(i, i + perBlock))));
  }
  const body = Buffer.concat(parts);
  const dir = gzipSync(JSON.stringify({ keys, sizes: parts.map((p) => p.length) }));
  const file = Buffer.concat([body, dir]);
  const read = vi.fn(async (_u: string, s: number, e: number) => new Uint8Array(file.subarray(s, e)).buffer);
  const index = { version: 1, url: 'https://d/x.idx', bytes: file.length, dir: [body.length, file.length], places: rows.length, search: { name: 'n' } } as NameIndex;
  return { read, open: () => openNameIndex(index, read) };
}

const villages: Entry[] = [
  ...['Bareilly', 'Moradabad', 'Gonda', 'Sitapur'].flatMap((d, i): Entry[] =>
    Array.from({ length: 5 }, (_, j) => ['rampur', 0, 'Rampur', `${d}, Uttar Pradesh`, 79 + i, 27 + j])),
  ['rampura', 0, 'Rampura', 'Jalaun, Uttar Pradesh', 79, 26],
  ['rampur', 1, 'New Rampur', 'Pune, Maharashtra', 73, 18],
  ['newrampur', 0, 'New Rampur', 'Pune, Maharashtra', 73, 18],
  ['560034', 0, '560034', 'Agara, Karnataka', 77.6, 12.9, 77.7, 13],
  ['agara', 2, '560034', 'Agara, Karnataka', 77.6, 12.9, 77.7, 13, 'Agara'],
  ['zunheboto', 0, 'Zunheboto', 'Nagaland', 94.5, 26],
];

describe('what a search can mean', () => {
  it('tries all of it, then a name and where it is, either way round', () => {
    expect(readings('rampur bareilly').map((r) => [r.key, r.near.join(' ')])).toEqual([
      ['rampurbareily', ''], ['rampur', 'bareily'], ['bareily', 'rampur']]);
  });
  it('takes the part before a comma as the name', () => {
    expect(readings('Ram Nagar, Agra')[1]).toEqual({ key: 'ramnagar', near: ['agra'] });
  });
  it('keeps one digit and drops one letter', () => {
    expect(readings('7')).toHaveLength(1);
    expect(readings('a')).toEqual([]);
    expect(readings('  ')).toEqual([]);
  });
});

describe('searching an index', () => {
  it('finds a code and an area by its first letters', async () => {
    const { open } = pack(villages, 4);
    expect(await open().search('5600')).toEqual([{ name: '560034', context: 'Agara, Karnataka', bbox: [77.6, 12.9, 77.7, 13], via: '', tier: 0, exact: false }]);
    expect((await open().search('AGARA'))[0]).toMatchObject({ name: '560034', via: 'Agara' });
  });
  it('puts whole names before names that only start with the search, and gives at most eight', async () => {
    const hits = await pack(villages, 4).open().search('rampur');
    expect(hits).toHaveLength(8);
    expect(hits.every((h) => h.name === 'Rampur')).toBe(true);
  });
  it('narrows a common name by the place typed after it, across blocks', async () => {
    const hits = await pack(villages, 4).open().search('rampur sitapur');
    expect(new Set(hits.map((h) => h.context))).toEqual(new Set(['Sitapur, Uttar Pradesh']));
    expect(hits).toHaveLength(5);
  });
  it('finds a place by a later word of its name', async () => {
    expect((await pack(villages, 50).open().search('rampur pune'))[0].name).toBe('New Rampur');
  });
  it('gives nothing for a name the layer has not got', async () => {
    expect(await pack(villages, 4).open().search('timbuktu')).toEqual([]);
  });
  it('reads the directory once and a block once', async () => {
    const { read, open } = pack(villages, 4);
    const ix = open();
    await ix.search('zunheboto');
    await ix.search('zunheb');
    expect(read).toHaveBeenCalledTimes(2);
  });
  it('tries again after a failed read', async () => {
    const { read, open } = pack(villages, 4);
    read.mockRejectedValueOnce(new Error('offline'));
    const ix = open();
    await expect(ix.search('zunheboto')).rejects.toThrow('offline');
    expect(await ix.search('zunheboto')).toHaveLength(1);
  });
  it('finds one of a very common name by where it is, however far down', async () => {
    const many: Entry[] = Array.from({ length: 160 }, (_, i) => ['talab', 0, 'Talab', `D${String(i).padStart(3, '0')}, Rajasthan`, 75, 26]);
    const { read, open } = pack([...many, ['talabad', 0, 'Talabad', 'Agra', 78, 27]], 4);
    expect((await open().search('talab, d158'))[0].context).toBe('D158, Rajasthan');
    read.mockClear();
    await open().search('talab');
    expect(read.mock.calls.length, 'a plain name reads few').toBeLessThan(9);
  });
});
