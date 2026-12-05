// Parquet range reads through the CDN, hedged with R2.
//
// The R2 binding skips every cache: a query of LGD_Villages made ~30 column-chunk reads
// that took 470-700 ms from R2. The same files are public at data.bharatlas.com (the
// bucket's custom domain: Cloudflare's CDN, Smart Tiered Cache, immutable, range reads
// answered from cache), where the same reads took ~20 ms. But a file not yet in the
// colo's cache made the CDN fetch all of it before answering (438 MB: 12 s).
//
// So a read asks the CDN first and, without its bytes within CDN_HEAD_START_MS, asks R2
// as well; the first good answer wins and the CDN request is dropped if R2 wins. A cold
// file costs about what it did (R2, plus the head start once), and once R2 has won, the
// rest of the call's reads of that file go straight to R2.
//
// The head start waits for the bytes, not the headers: while a colo fills its cache
// (dropping our request does not stop the fill) the CDN sends a range read's headers at
// once and its bytes only as the fill reaches them (measured: 5.3 s for reads whose
// headers came in time).
//
// The CDN's answer is used only when it is exactly the bytes asked for from the upload
// the footer was read from (status 206, content-range, length, etag); anything else is
// read from R2, pinned to that etag as before (parquet-r2.ts pinnedGet).
//
// Streamed reads (AsyncBuffer.stream: an export's geometry pages, up to ~100 MB, read
// lazily and often stopped early, parquet-column-stream.ts) stay on R2: racing a stream
// means holding two bodies, and the gain is in the many small reads.
import { R2_PUBLIC_BASE } from './r2-keys';

/** How long the CDN has to deliver a read's bytes before R2 is asked too. A warm CDN
 *  answers small reads in ~20 ms and 16 MB in ~90 ms; R2 range reads take 100-400 ms
 *  each; a cold CDN takes seconds. */
export const CDN_HEAD_START_MS = 150;

/** Cloudflare's Free plan caches files up to 512 MB; past that the CDN answers every read
 *  from R2 (cf-cache-status BYPASS), so asking it only adds a hop. */
export const CDN_CACHE_MAX_BYTES = 512 * 1024 * 1024;

/** An object version, as the file was opened (parquet-r2.ts head). */
export type ObjectVersion = { key: string; size: number; etag: string };

export interface CdnReads {
  /** Bytes [start, start + length) of `obj`: from the CDN, or from `fromR2`. */
  read(obj: ObjectVersion, start: number, length: number, fromR2: () => Promise<ArrayBuffer>): Promise<ArrayBuffer>;
  /** How many reads the CDN answered. */
  hits(): number;
}

/** The kill switch: CDN_READS = "on" (wrangler.toml) turns hedged reads on; anything else, off. */
export function cdnReadsOn(env: { CDN_READS?: string } | undefined): boolean {
  return env?.CDN_READS === 'on';
}

/** R2 binding etags are bare; HTTP etags are quoted and may be weak (W/"..."). */
const bareEtag = (e: string) => e.replace(/^W\//, '').replace(/^"(.*)"$/, '$1');

export function sameEtag(http: string | null, r2: string): boolean {
  if (!http) return false;
  const a = bareEtag(http);
  return a !== '' && a === bareEtag(r2);
}

const urlOf = (key: string) => `${R2_PUBLIC_BASE}/${key.split('/').map(encodeURIComponent).join('/')}`;

/** The response's bytes if they are exactly [start, start + length) of `obj`, else null. */
async function exactBytes(res: Response, obj: ObjectVersion, start: number, length: number): Promise<ArrayBuffer | null> {
  const ok = res.status === 206 && sameEtag(res.headers.get('etag'), obj.etag)
    && res.headers.get('content-range') === `bytes ${start}-${start + length - 1}/${obj.size}`;
  try {
    if (!ok) {
      await res.body?.cancel();
      return null;
    }
    const data = await res.arrayBuffer();
    return data.byteLength === length ? data : null;
  } catch {
    return null; // the body failed or was dropped (R2 won)
  }
}

const later = (ms: number) => {
  let timer!: ReturnType<typeof setTimeout>;
  const p = new Promise<'late'>((r) => { timer = setTimeout(() => r('late'), ms); });
  return { p, stop: () => clearTimeout(timer) };
};

/** Hedged reads for one call: `fetcher` is the Worker's fetch. */
export function cdnReads(fetcher: typeof fetch, opts: { headStartMs?: number } = {}): CdnReads {
  const headStartMs = opts.headStartMs ?? CDN_HEAD_START_MS;
  const skip = new Set<string>(); // keys the CDN was cold or wrong for, in this call
  let hits = 0;

  /** The first good answer of the CDN's (null: none) and R2's; R2's error when neither has
   *  one. `r2Won` runs when R2 answers first. */
  const firstOf = (cdn: Promise<ArrayBuffer | null>, r2: Promise<ArrayBuffer>, r2Won: () => void) =>
    new Promise<ArrayBuffer>((resolve, reject) => {
      let done = false;
      let cdnOver = false;
      let r2Error: { e: unknown } | null = null;
      r2.then((v) => { if (!done) { done = true; r2Won(); resolve(v); } },
        (e) => { r2Error = { e }; if (cdnOver && !done) { done = true; reject(e); } });
      void cdn.then((v) => {
        cdnOver = true;
        if (done) return;
        if (v) { done = true; hits++; resolve(v); } else if (r2Error) { done = true; reject(r2Error.e); }
      });
    });

  return {
    async read(obj, start, length, fromR2) {
      if (length <= 0 || obj.size > CDN_CACHE_MAX_BYTES || skip.has(obj.key)) return fromR2();
      const abort = new AbortController();
      const bytes = fetcher(urlOf(obj.key), {
        headers: { range: `bytes=${start}-${start + length - 1}` },
        signal: abort.signal,
      }).then((res) => exactBytes(res, obj, start, length), () => null);
      const headStart = later(headStartMs);
      const first = await Promise.race([bytes, headStart.p]);
      headStart.stop();
      if (first === 'late') {
        // Cold or filling in this colo: R2 too; if R2 wins, the rest of this call's reads of the file go to R2 at once.
        return firstOf(bytes, fromR2(), () => { skip.add(obj.key); abort.abort(); });
      }
      if (first) { hits++; return first; }
      skip.add(obj.key); // the CDN cannot vouch for this file (another upload, an error)
      return fromR2();
    },
    hits: () => hits,
  };
}

// ── The bucket carries them ─────────────────────────────────────────────────

const CDN = Symbol('cdn');

/** The hedged reads a bucket from withCdn carries, if any (parquet-r2.ts reads through them). */
export function cdnOf(r2: R2Bucket): CdnReads | undefined {
  return (r2 as unknown as { [CDN]?: CdnReads })[CDN];
}

/** `r2`, carrying `cdn` for the parquet readers below it; everything else is `r2`'s. */
export function withCdn(r2: R2Bucket, cdn: CdnReads): R2Bucket {
  return new Proxy(r2, {
    get(target, prop) {
      if (prop === CDN) return cdn;
      const v = Reflect.get(target, prop);
      return typeof v === 'function' ? v.bind(target) : v;
    },
  });
}
