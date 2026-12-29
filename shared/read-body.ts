// Reading a request's body up to a cap, for web's and collect's Functions. The
// cap holds without a content-length too: the body is read in pieces and
// dropped once it passes `max`, so a huge or endless one is never held in memory.

export type JsonBody = Record<string, unknown>;

/** Room for any of the site's small forms (a layer request, feedback, a vote). */
export const MAX_FORM_BYTES = 65_536;

/** A body over its cap; `error` says so in plain words (answer it with 413). */
export class TooLarge {
  constructor(readonly error: string) {}
}

const size = (bytes: number) => (bytes >= 1_000_000 ? `${bytes / 1_000_000} MB` : `${Math.floor(bytes / 1024)} KB`);

/** The request's bytes, or TooLarge when there are more than `max`. */
export async function readBytes(req: Request, max: number): Promise<Uint8Array | TooLarge> {
  const tooLarge = () => new TooLarge(`request too large: the limit is ${size(max)}`);
  if (Number(req.headers.get('content-length') || 0) > max) return tooLarge();
  if (!req.body) return new Uint8Array(0);
  const parts: Uint8Array[] = [];
  let total = 0;
  const reader = req.body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > max) { await reader.cancel(); return tooLarge(); }
    parts.push(value);
  }
  const bytes = new Uint8Array(total);
  let at = 0;
  for (const p of parts) { bytes.set(p, at); at += p.byteLength; }
  return bytes;
}

/** The request's JSON object (null when it is not one, or its body breaks off), or TooLarge. */
export async function readJson(req: Request, max: number): Promise<JsonBody | null | TooLarge> {
  try {
    const bytes = await readBytes(req, max);
    if (bytes instanceof TooLarge) return bytes;
    const b = JSON.parse(new TextDecoder().decode(bytes));
    return b && typeof b === 'object' && !Array.isArray(b) ? (b as JsonBody) : null;
  } catch {
    return null;
  }
}
