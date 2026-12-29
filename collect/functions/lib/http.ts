// JSON response helpers. Same-origin in practice (collect calls its own /api),
// but tag permissive CORS so tools can read too.

import { readBytes, readJson as readJsonUpTo, TooLarge, type JsonBody } from '../../../shared/read-body';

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

export { readBytes, TooLarge, type JsonBody };

/** The request's JSON object (null when it is not one), or TooLarge when the
 *  body is over `max` bytes (shared/read-body.ts). */
export const readJson = (req: Request, max = MAX_JSON_BYTES): Promise<JsonBody | null | TooLarge> => readJsonUpTo(req, max);
