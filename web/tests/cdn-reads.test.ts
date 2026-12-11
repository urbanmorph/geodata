// A parquet's row reads went to R2 through the binding, which skips every cache: 29
// column-chunk reads of LGD_Villages took 470-700 ms. The same bytes are public at
// data.bharatlas.com behind the CDN (19-21 ms warm), but a file not yet in the colo's
// cache made the CDN fetch all of it first (12 s). So each read asks the CDN first and,
// with no answer within a short head start, R2 as well: the first good answer wins, and
// anything the CDN cannot vouch for (status, range, length, etag) is read from R2.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { cdnReads, cdnReadsOn, sameEtag, withCdn, cdnOf, CDN_CACHE_MAX_BYTES, CDN_HEAD_START_MS } from '../functions/lib/cdn-reads';
import { asyncBufferFromR2, clearHeadCache, clearMetadataCache, StaleObjectError } from '../functions/lib/parquet-r2';
import { coloBucket, coloCache, coloOf, withColoReads } from '../functions/lib/colo-cache';
import { noteCall, timedCall } from '../functions/lib/api-calls';
import { fakeR2 } from './helpers/fake-r2';
import { settle } from './helpers/fake-clock';

const A = readFileSync(new URL('./fixtures/value-index.parquet', import.meta.url));
const B = readFileSync(new URL('./fixtures/nearby-points-rounded.parquet', import.meta.url));
const KEY = 'admin/villages/LGD_Villages.parquet';

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

type CdnOpts = { delay?: number; bodyDelay?: number; status?: number; etag?: string | null; body?: Buffer; short?: boolean; range?: string; fail?: boolean };

/** A fetch standing in for data.bharatlas.com: serves `objects` as the CDN would, with
 *  each answer shaped by `opts` (how late its headers and its body, which status and etag),
 *  recording each request. */
function fakeCdn(objects: Record<string, Buffer>, etagOf: (k: string) => string, opts: CdnOpts = {}) {
  const calls: Array<{ url: string; range: string | null; aborted: () => boolean }> = [];
  const fetcher = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = String(input);
    const range = new Headers(init?.headers).get('range');
    const signal = init?.signal ?? undefined;
    calls.push({ url, range, aborted: () => !!signal?.aborted });
    if (opts.delay) {
      await new Promise<void>((resolve, reject) => {
        const t = setTimeout(resolve, opts.delay);
        signal?.addEventListener('abort', () => { clearTimeout(t); reject(new DOMException('aborted', 'AbortError')); });
      });
    }
    if (opts.fail) throw new Error('network down');
    const key = decodeURIComponent(new URL(url).pathname.slice(1));
    const buf = opts.body ?? objects[key];
    const [, s, e] = /bytes=(\d+)-(\d+)/.exec(range ?? '')!;
    const start = Number(s), end = Number(e) + 1;
    let data = buf.subarray(start, end);
    if (opts.short) data = data.subarray(0, data.length - 1);
    const headers = new Headers({ 'content-range': opts.range ?? `bytes ${start}-${end - 1}/${buf.byteLength}` });
    const etag = opts.etag === undefined ? `"${etagOf(key)}"` : opts.etag;
    if (etag !== null) headers.set('etag', etag);
    const bytes = opts.status === 200 ? buf : data;
    // A colo filling its cache answers a range read's headers at once and its bytes as the fill reaches them.
    const body = opts.bodyDelay
      ? new ReadableStream<Uint8Array>({ async pull(c) { await sleep(opts.bodyDelay!); c.enqueue(new Uint8Array(bytes)); c.close(); } })
      : bytes;
    return new Response(body, { status: opts.status ?? 206, headers });
  };
  return { fetcher, calls };
}

/** fake-r2's etag for `objects[k]`, read from a head. */
async function r2Etag(r2: R2Bucket, k: string) {
  return (await r2.head(k))!.etag;
}

async function setup(cdnOpts: CdnOpts = {}, opts: { headStartMs?: number; objects?: Record<string, Buffer>; r2Delay?: number } = {}) {
  const objects = opts.objects ?? { [KEY]: A };
  const gets: Array<[string, number, number]> = [];
  const base = fakeR2(objects, gets);
  const etags: Record<string, string> = {};
  for (const k of Object.keys(objects)) etags[k] = await r2Etag(base, k);
  const r2 = opts.r2Delay
    ? ({ ...base, head: base.head, get: async (...a: Parameters<R2Bucket['get']>) => { await sleep(opts.r2Delay!); return base.get(...a); } } as unknown as R2Bucket)
    : base;
  const cdnServer = fakeCdn(objects, (k) => etags[k], cdnOpts);
  const cdn = cdnReads(cdnServer.fetcher, { headStartMs: opts.headStartMs ?? 30 });
  const file = await asyncBufferFromR2(withCdn(r2, cdn), KEY);
  return { file, cdn, gets, calls: cdnServer.calls, objects };
}

const expectBytes = (got: ArrayBuffer, buf: Buffer, start: number, end: number) =>
  expect(new Uint8Array(got)).toEqual(new Uint8Array(buf.subarray(start, end)));

beforeEach(() => { clearHeadCache(); clearMetadataCache(); });
afterEach(() => { vi.useRealTimers(); });

describe('hedged reads: the CDN first, R2 after a head start', () => {
  it('a warm CDN answers: no R2 read, the bytes are the file\'s', async () => {
    const { file, cdn, gets, calls } = await setup();
    expectBytes(await file.slice(100, 400), A, 100, 400);
    expect(gets).toEqual([]);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe(`https://data.bharatlas.com/${KEY}`);
    expect(calls[0].range).toBe('bytes=100-399');
    expect(cdn.hits()).toBe(1);
  });

  it('a CDN slower than the head start loses to R2, which is then read for the rest of the call', async () => {
    vi.useFakeTimers();
    const { file, cdn, gets, calls } = await setup({ delay: 400 });
    const { value, ms } = await settle(file.slice(10, 50));
    expectBytes(value, A, 10, 50);
    expect(ms).toBe(30); // R2 answers at the end of the 30 ms head start, not when the CDN would (400)
    expect(gets).toEqual([[KEY, 10, 50]]);
    expect(calls[0].aborted()).toBe(true); // the loser is let go
    expect(cdn.hits()).toBe(0);
    expectBytes(await file.slice(60, 80), A, 60, 80);
    expect(calls).toHaveLength(1); // a cold file is not asked again in this call
  });

  it('headers in time but bytes late (a colo filling its cache) lose to R2 too', async () => {
    vi.useFakeTimers();
    const { file, cdn, gets } = await setup({ bodyDelay: 400 });
    const { value, ms } = await settle(file.slice(10, 50));
    expectBytes(value, A, 10, 50);
    expect(ms).toBe(30);
    expect(gets).toEqual([[KEY, 10, 50]]);
    expect(cdn.hits()).toBe(0);
  });

  it('a CDN answer that arrives after the head start still wins when R2 is slower, and the CDN is asked again', async () => {
    vi.useFakeTimers();
    const { file, cdn, gets, calls } = await setup({ delay: 60 }, { r2Delay: 300 });
    const { value, ms } = await settle(file.slice(0, 64));
    expectBytes(value, A, 0, 64);
    expect(ms).toBe(60);
    expect(cdn.hits()).toBe(1);
    expect(gets).toEqual([]); // R2 was asked (and is ignored) but its slow get never got to the bytes
    expectBytes((await settle(file.slice(64, 128))).value, A, 64, 128);
    expect(calls).toHaveLength(2); // slow but warm: not taken for cold
  });

  const bad: Array<[string, CdnOpts]> = [
    ['a network error', { fail: true }],
    ['a 416', { status: 416 }],
    ['a 200 (the whole file) instead of a 206', { status: 200 }],
    ['a short body', { short: true }],
    ['another range', { range: 'bytes 0-9/999' }],
    ['another upload (etag mismatch)', { etag: '"0123456789abcdef0123456789abcdef"', body: B }],
    ['no etag', { etag: null }],
  ];
  for (const [what, opts] of bad) {
    it(`${what} is read from R2 instead`, async () => {
      const { file, cdn, gets } = await setup(opts);
      expectBytes(await file.slice(20, 120), A, 20, 120);
      expect(gets).toEqual([[KEY, 20, 120]]);
      expect(cdn.hits()).toBe(0);
    });
  }

  it('a loser that fails later raises no unhandled rejection', async () => {
    const unhandled: unknown[] = [];
    const on = (e: unknown) => unhandled.push(e);
    process.on('unhandledRejection', on);
    vi.useFakeTimers();
    try {
      // CDN slow then failing, R2 wins
      const one = await setup({ delay: 80, fail: true });
      expectBytes((await settle(one.file.slice(0, 10))).value, A, 0, 10);
      await vi.advanceTimersByTimeAsync(100); // the CDN fails at 80
      // CDN wins after the head start, R2 then fails (the object changed under the key)
      const objects = { [KEY]: A };
      const two = await setup({ delay: 50 }, { objects, r2Delay: 100 });
      const p = two.file.slice(0, 10);
      await vi.advanceTimersByTimeAsync(70); // the CDN answered at 50; R2's get is still asleep
      objects[KEY] = B;
      expectBytes(await p, A, 0, 10);
      await vi.advanceTimersByTimeAsync(150); // R2 wakes at 130 into the changed object and fails
    } finally {
      vi.useRealTimers();
      await new Promise((r) => setImmediate(r)); // let node report any unhandled rejection
      process.off('unhandledRejection', on);
    }
    expect(unhandled).toEqual([]);
  });

  it('when both fail, the R2 failure is the answer (an overwrite stays a StaleObjectError)', async () => {
    const objects = { [KEY]: A };
    const { file } = await setup({ delay: 80, fail: true }, { objects });
    objects[KEY] = B;
    await expect(file.slice(0, 10)).rejects.toBeInstanceOf(StaleObjectError);
  });

  it('files past the CDN cache limit never ask the CDN', async () => {
    const big = { [KEY]: A };
    const r2 = fakeR2(big);
    const sized = { ...r2, head: async (k: string) => ({ ...(await r2.head(k))!, size: CDN_CACHE_MAX_BYTES + 1 }) } as unknown as R2Bucket;
    const { fetcher, calls } = fakeCdn(big, () => 'x');
    const file = await asyncBufferFromR2(withCdn(sized, cdnReads(fetcher)), KEY);
    await file.slice(0, 10);
    expect(calls).toEqual([]);
  });

  it('streams (large pages) stay on R2', async () => {
    const { file, calls, gets } = await setup();
    const parts: Uint8Array[] = [];
    for await (const p of file.stream!(0, 100)) parts.push(p);
    expect(Buffer.concat(parts)).toEqual(A.subarray(0, 100));
    expect(calls).toEqual([]);
    expect(gets).toEqual([[KEY, 0, 100]]);
  });

  it('many reads, CDN and R2 mixed, give the same bytes as R2 alone', async () => {
    const { file } = await setup({ delay: 5 }, { headStartMs: 1 });
    const plain = await asyncBufferFromR2(fakeR2({ [KEY]: A }), KEY);
    const ranges = [[0, 7], [7, 900], [1000, 1001], [A.byteLength - 50, A.byteLength]];
    for (const [s, e] of ranges) expect(new Uint8Array(await file.slice(s, e))).toEqual(new Uint8Array(await plain.slice(s, e)));
  });

  it('the head start is short: the cold case costs about what R2 alone does', () => {
    expect(CDN_HEAD_START_MS).toBeLessThanOrEqual(200);
  });
});

describe('sameEtag', () => {
  it('compares R2\'s bare etag with the CDN\'s quoted or weak one', () => {
    expect(sameEtag('"a37a4321-7"', 'a37a4321-7')).toBe(true);
    expect(sameEtag('W/"a37a4321-7"', 'a37a4321-7')).toBe(true);
    expect(sameEtag('a37a4321-7', '"a37a4321-7"')).toBe(true);
    expect(sameEtag('"a37a4321-6"', 'a37a4321-7')).toBe(false);
    expect(sameEtag(null, 'a37a4321-7')).toBe(false);
    expect(sameEtag('""', '')).toBe(false);
  });
});

describe('the kill switch', () => {
  it('is on only when CDN_READS is "on"', () => {
    expect(cdnReadsOn({ CDN_READS: 'on' })).toBe(true);
    expect(cdnReadsOn({ CDN_READS: 'off' })).toBe(false);
    expect(cdnReadsOn({})).toBe(false);
    expect(cdnReadsOn(undefined)).toBe(false);
  });

  it('production turns it on in wrangler.toml', () => {
    const toml = readFileSync(new URL('../wrangler.toml', import.meta.url), 'utf8');
    expect(toml).toMatch(/^CDN_READS = "on"$/m);
  });
});

describe('withColoReads', () => {
  const run = async (env: Record<string, unknown>) => {
    const objects = { [KEY]: A };
    const r2 = fakeR2(objects);
    const etag = await r2Etag(r2, KEY);
    const { fetcher, calls } = fakeCdn(objects, () => etag);
    const points: AnalyticsEngineDataPoint[] = [];
    const fullEnv = { R2: r2, API_CALLS: { writeDataPoint: (p: AnalyticsEngineDataPoint) => points.push(p) }, ...env };
    const handler = timedCall(async (ctx: { request: Request; env: typeof fullEnv; waitUntil: (p: Promise<unknown>) => void }) => {
      noteCall(ctx.request, { subject: 'lgd_villages' });
      const got = await withColoReads(ctx, 'v1', async (b) => {
        expect(coloOf(b)).toBeDefined(); // the colo cache still reaches readers below
        const file = await asyncBufferFromR2(b, KEY);
        return new Uint8Array(await file.slice(0, 16));
      }, null, fetcher);
      return new Response(got);
    });
    const res = await handler({ request: new Request('https://bharatlas.com/api/v1/layers/lgd_villages/query'), env: fullEnv, waitUntil: () => {} });
    expect(new Uint8Array(await res.arrayBuffer())).toEqual(new Uint8Array(A.subarray(0, 16)));
    return { calls, doubles: points[0].doubles! };
  };

  it('with CDN_READS on, reads go to the CDN and the call notes how many it answered', async () => {
    const { calls, doubles } = await run({ CDN_READS: 'on' });
    expect(calls).toHaveLength(1);
    expect(doubles.slice(2)).toEqual([1, 0, 0, 1]); // R2 reads (the head), colo hits, partial, CDN reads
  });

  it('with CDN_READS off (or unset), it never fetches', async () => {
    for (const env of [{ CDN_READS: 'off' }, {}]) {
      clearHeadCache();
      const { calls, doubles } = await run(env);
      expect(calls).toEqual([]);
      expect(doubles.slice(2)).toEqual([2, 0, 0, 0]); // the head and the row read
    }
  });

  it('a CDN-reading bucket keeps the colo cache of the bucket below it', () => {
    const colo = coloCache(null, () => {});
    const b = withCdn(coloBucket(fakeR2({}), colo, 'v1'), cdnReads(async () => new Response()));
    expect(coloOf(b)).toBe(colo);
    expect(cdnOf(b)).toBeDefined();
    expect(cdnOf(fakeR2({}))).toBeUndefined();
  });
});
