// JSON response helpers. Same-origin in practice (collect calls its own /api),
// but tag permissive CORS so tools can read too.

export const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), {
    status,
    headers: {
      'content-type': 'application/json',
      'access-control-allow-origin': '*',
    },
  });

export const bad = (status: number, error: string): Response => json(status, { error });

/** Largest JSON body any endpoint reads: D1 stores a record in one row of at
 *  most 2 MB, so a bigger point could never be saved. A record's shape is at
 *  most ~400 KB (MAX_VERTICES); a form at most 256 KB. */
export const MAX_JSON_BYTES = 2_000_000;
/** Largest import request. The app sends at most 5000 rows and 8 MB per
 *  request (import/report.ts), so a map's 100,000-row cap is 20+ requests;
 *  10 MB keeps one parse well inside a Worker's 128 MB. */
export const MAX_IMPORT_BYTES = 10_000_000;

export type JsonBody = Record<string, unknown>;

/** A body over its cap; `error` says so in plain words (answer it with 413). */
export class TooLarge {
  constructor(readonly error: string) {}
}

/** The request's JSON object (null when it is not one), or TooLarge when the
 *  body is over `max` bytes. The cap holds without a content-length too: the
 *  body is read in pieces and dropped once it passes `max`. */
export async function readJson(req: Request, max = MAX_JSON_BYTES): Promise<JsonBody | null | TooLarge> {
  const tooLarge = () => new TooLarge(`request too large: the limit is ${max / 1_000_000} MB`);
  if (Number(req.headers.get('content-length') || 0) > max) return tooLarge();
  if (!req.body) return null;
  const parts: Uint8Array[] = [];
  let size = 0;
  const reader = req.body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > max) { await reader.cancel(); return tooLarge(); }
    parts.push(value);
  }
  const bytes = new Uint8Array(size);
  let at = 0;
  for (const p of parts) { bytes.set(p, at); at += p.byteLength; }
  try {
    const b = JSON.parse(new TextDecoder().decode(bytes));
    return b && typeof b === 'object' && !Array.isArray(b) ? (b as JsonBody) : null;
  } catch {
    return null;
  }
}
