// @vitest-environment happy-dom
// Filter & export for a layer over LARGE_FILTER_BYTES runs on the API: the
// count (with each format's estimated size) is one /export?estimate=1 call,
// export is a streamed /export download, and the
// browser never hands the layer's parquet to DuckDB-WASM (a 2.3 GB parquet
// read whole crashed the tab). Smaller layers keep the DuckDB path.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

vi.mock('../src/db', () => ({
  query: vi.fn(async () => [{ n: 3 }]),
  getDb: vi.fn(async () => ({})),
  exportFilteredParquet: vi.fn(),
  exportFilteredGeoJSON: vi.fn(async () => new Blob(['{}'])),
  exportFilteredKML: vi.fn(),
}));
vi.mock('../src/catalog', () => ({ getCatalog: vi.fn(async () => ({ layers: [] })) }));

import * as db from '../src/db';
import { mountFilterPanel } from '../src/filter';
import { arrangeColumns } from '../src/filter-schema';
import type { ColumnStats } from '../src/filter-schema';

const MB = 1024 * 1024;
const PARQUET = 'https://r2.example/water/x.parquet';
const cols: ColumnStats[] = [
  { name: 'sname', type: 'string', distinct: 3, nullFrac: 0, topValues: [{ v: 'KA', n: 10 }, { v: 'MH', n: 8 }, { v: 'SK', n: 2 }] },
  { name: 'LG_2', type: 'string', distinct: 2, nullFrac: 0, topValues: [{ v: 'Pediplain', n: 12 }, { v: 'Valley', n: 8 }] },
];

function layer(bytes: number) {
  return {
    id: 'big', level: 'big', source: 'Bhuvan',
    parquet: { url: PARQUET, bytes },
    geojson: { url: 'https://r2.example/water/x.geojson.zip' },
  };
}

function mount(bytes: number) {
  document.body.innerHTML = '<div id="c"></div>';
  const onCount = vi.fn();
  mountFilterPanel(layer(bytes), document.getElementById('c')!, arrangeColumns(cols, 20), 20, { onClose: () => {}, onCount });
  return { onCount };
}

const chip = (col: string, v: string) =>
  document.querySelector<HTMLButtonElement>(`.filter-panel__field[data-col="${col}"] .filter-chip[data-value="${v}"]`)!;
const allDbCalls = () => Object.values(db).flatMap((f) => (vi.isMockFunction(f) ? f.mock.calls : []));
const dbSawParquet = () => allDbCalls().some((args) => JSON.stringify(args).includes(PARQUET));

let fetchMock: ReturnType<typeof vi.fn>;
const plan = (total: number, geojson: number, csv = geojson / 10) =>
  new Response(JSON.stringify({ data: { total, estimated_bytes: { geojson, kml: geojson, csv } } }), { status: 200 });
let clicked: string[];

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  clicked = [];
  fetchMock = vi.fn(async () => plan(7, 2_000_000));
  vi.stubGlobal('fetch', fetchMock);
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    clicked.push(this.href);
  });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('a layer over LARGE_FILTER_BYTES', () => {
  it('counts with one estimate call carrying the filters', async () => {
    const { onCount } = mount(2300 * MB);
    chip('sname', 'KA').click();
    chip('LG_2', 'Pediplain').click();
    await vi.advanceTimersByTimeAsync(400);
    const calls = fetchMock.mock.calls.map((c) => String(c[0])).filter((u) => u.includes('/api/v1/layers/'));
    expect(calls).toHaveLength(1);
    const u = new URL(calls[0], 'http://x');
    expect(u.pathname).toBe('/api/v1/layers/big/export');
    expect(u.searchParams.get('estimate')).toBe('1');
    expect(JSON.parse(u.searchParams.get('filter')!)).toEqual([
      { col: 'sname', kind: 'in', values: ['KA'] },
      { col: 'LG_2', kind: 'in', values: ['Pediplain'] },
    ]);
    expect(onCount).toHaveBeenLastCalledWith(7);
    expect(document.querySelector('#filter-summary')!.textContent).toMatch(/7/);
  });

  it('exports by streaming from /export, and offers CSV instead of Parquet', async () => {
    mount(2300 * MB);
    expect(document.querySelector('[data-fmt="parquet"]')).toBeNull();
    chip('sname', 'SK').click();
    await vi.advanceTimersByTimeAsync(400);
    document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(clicked).toHaveLength(1);
    const u = new URL(clicked[0]);
    expect(u.pathname).toBe('/api/v1/layers/big/export');
    expect(u.searchParams.get('format')).toBe('csv');
    expect(JSON.parse(u.searchParams.get('filter')!)).toEqual([{ col: 'sname', kind: 'in', values: ['SK'] }]);
  });

  it('never gives the layer parquet to DuckDB-WASM (no file read in the browser)', async () => {
    mount(2300 * MB);
    chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400);
    document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(dbSawParquet()).toBe(false);
    expect(vi.mocked(db.getDb)).not.toHaveBeenCalled();
  });

  it('above the export cap says so, and points a single state to the per-state zip', async () => {
    fetchMock.mockImplementation(async () => plan(60_000, 50 * MB));
    mount(2300 * MB);
    chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400);
    document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(clicked).toHaveLength(0);
    const msg = document.querySelector('#filter-status')!.textContent!;
    expect(msg).toMatch(/60,000/);
    expect(msg).toMatch(/50,000/);
    expect(msg).toMatch(/per-state zip/);
  });
});

describe('export size cap on a large layer', () => {
  it('a CSV estimated over the cap is refused with the estimate; under the cap it exports', async () => {
    fetchMock.mockImplementation(async () => plan(41_448, 1_440 * MB, 140 * MB));
    mount(2300 * MB);
    chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400);
    document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(clicked).toHaveLength(0);
    const msg = document.querySelector('#filter-status')!.textContent!;
    expect(msg).toMatch(/41,448/);
    expect(msg).toMatch(/140 MB/);
    expect(msg).toMatch(/per-state zip/);
    fetchMock.mockImplementation(async () => plan(159, 6 * MB, 1 * MB));
    chip('sname', 'KA').click(); chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400);
    document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(clicked).toHaveLength(1);
    expect(new URL(clicked[0]).searchParams.get('format')).toBe('csv');
  });
});

describe('shape exports on large layers (back on after the 18 Nov 2026 pause)', () => {
  it('the large-layer panel offers CSV, GeoJSON and KML, and GeoJSON streams from /export', async () => {
    mount(2300 * MB);
    for (const f of ['csv', 'geojson', 'kml']) expect(document.querySelector(`[data-fmt="${f}"]`), f).not.toBeNull();
    chip('sname', 'SK').click();
    await vi.advanceTimersByTimeAsync(400);
    document.querySelector<HTMLButtonElement>('[data-fmt="geojson"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(clicked).toHaveLength(1);
    expect(new URL(clicked[0]).searchParams.get('format')).toBe('geojson');
  });

  it('shapes spread over too much of the layer: GeoJSON is refused with CSV offered, CSV still exports', async () => {
    fetchMock.mockImplementation(async () => new Response(JSON.stringify({ data: {
      total: 900, estimated_bytes: { geojson: 5 * MB, kml: 5 * MB, csv: MB }, shape_bytes: 3 * 1024 * MB,
    } }), { status: 200 }));
    mount(2300 * MB);
    chip('sname', 'SK').click();
    await vi.advanceTimersByTimeAsync(400);
    document.querySelector<HTMLButtonElement>('[data-fmt="geojson"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(clicked).toHaveLength(0);
    expect(document.querySelector('#filter-status')!.textContent).toMatch(/CSV/);
    document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(clicked).toHaveLength(1);
  });
});

describe('a stale count never gates a newer filter\'s export', () => {
  it('the older, slower count arriving last does not replace the newer plan', async () => {
    // KA: a slow count over the cap. SK: a fast count under it.
    let releaseKA!: () => void;
    fetchMock.mockImplementation(async (url: string) => {
      const f = new URL(url, 'http://x').searchParams.get('filter')!;
      if (f.includes('"KA"')) {
        await new Promise<void>((r) => { releaseKA = r; });
        return plan(60_000, 50 * MB);
      }
      return plan(5, 1 * MB);
    });
    mount(2300 * MB);
    chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400); // KA's count is in flight
    chip('sname', 'KA').click(); // off
    chip('sname', 'SK').click();
    await vi.advanceTimersByTimeAsync(400); // SK counted
    releaseKA();
    await vi.advanceTimersByTimeAsync(10); // KA's stale answer lands
    document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(document.querySelector('#filter-status')!.textContent).not.toMatch(/60,000/);
    expect(clicked).toHaveLength(1);
    expect(JSON.parse(new URL(clicked[0]).searchParams.get('filter')!)).toEqual([{ col: 'sname', kind: 'in', values: ['SK'] }]);
  });
});

describe('a filtered export counts as a download of that layer and format', () => {
  it('pings the /api/dl counter for the format\'s own file without following the redirect', async () => {
    mount(29 * MB);
    chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400);
    document.querySelector<HTMLButtonElement>('[data-fmt="geojson"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    const pings = fetchMock.mock.calls.filter((c) => String(c[0]).startsWith('/api/dl/'));
    expect(pings).toHaveLength(1);
    expect(pings[0][0]).toBe('/api/dl/water/x.geojson.zip');
    expect(pings[0][1]).toMatchObject({ redirect: 'manual', keepalive: true });
  });
});

describe('a layer under LARGE_FILTER_BYTES', () => {
  it('keeps the in-browser DuckDB count and export', async () => {
    mount(29 * MB);
    expect(document.querySelector('[data-fmt="parquet"]')).not.toBeNull();
    chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400);
    expect(vi.mocked(db.query)).toHaveBeenCalled();
    expect(String(vi.mocked(db.query).mock.calls[0][0])).toContain(PARQUET);
    expect(fetchMock.mock.calls.some((c) => String(c[0]).includes('/api/v1/layers'))).toBe(false);
  });
});

describe('a large layer when the server is slow or broken', () => {
  const html502 = () => new Response('<html><body>502 Bad Gateway</body></html>', { status: 502, headers: { 'content-type': 'text/html' } });
  const exportPlanCalls = () => fetchMock.mock.calls.filter((c) => String(c[0]).includes('estimate=1')).length;

  it('an HTML 502 is a plain message, never "Unexpected token <"', async () => {
    fetchMock.mockImplementation(async () => html502());
    mount(2300 * MB);
    chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400);
    expect(document.querySelector('#filter-summary')!.textContent).toMatch(/count unavailable/);
    document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    const msg = document.querySelector('#filter-status')!.textContent!;
    expect(msg).toBe("Export failed: The server couldn't answer. Try again.");
    expect(msg).not.toMatch(/Unexpected token/);
    expect(clicked).toHaveLength(0);
  });

  it("the server's own error words are shown when it sends them", async () => {
    fetchMock.mockImplementation(async () => new Response(JSON.stringify({ error: 'unknown column x' }), { status: 400 }));
    mount(2300 * MB);
    chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400);
    document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(document.querySelector('#filter-status')!.textContent).toBe('Export failed: unknown column x');
  });

  it('a stalled count gives up after 15 s with the timeout message on export', async () => {
    fetchMock.mockImplementation((_u: string, init: RequestInit = {}) => new Promise((_ok, fail) => {
      init.signal?.addEventListener('abort', () => fail(init.signal!.reason), { once: true });
    }));
    mount(2300 * MB);
    chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400);
    expect(document.querySelector('#filter-summary')!.textContent).not.toMatch(/count unavailable/);
    await vi.advanceTimersByTimeAsync(15000);
    expect(document.querySelector('#filter-summary')!.textContent).toMatch(/count unavailable/);
    document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!.click();
    await vi.advanceTimersByTimeAsync(15010);
    expect(document.querySelector('#filter-status')!.textContent)
      .toBe('Export failed: This is taking too long. Check your connection and try again.');
  });

  it('the export buttons are off while an export is being prepared, so a double tap starts one', async () => {
    fetchMock.mockImplementation(async () => html502());
    mount(2300 * MB);
    chip('sname', 'KA').click();
    await vi.advanceTimersByTimeAsync(400); // the count failed: no plan kept
    let release!: (r: Response) => void;
    fetchMock.mockImplementation(() => new Promise<Response>((r) => { release = r; }));
    const before = exportPlanCalls();
    const csv = document.querySelector<HTMLButtonElement>('[data-fmt="csv"]')!;
    csv.click();
    await vi.advanceTimersByTimeAsync(1);
    expect(csv.disabled).toBe(true);
    csv.click();
    await vi.advanceTimersByTimeAsync(1);
    expect(exportPlanCalls() - before).toBe(1);
    release(plan(5, MB));
    await vi.advanceTimersByTimeAsync(10);
    expect(clicked).toHaveLength(1);
    expect(csv.disabled).toBe(false);
  });
});
