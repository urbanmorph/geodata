// Client-side helpers: parse the collection id + mode + token from the URL
// (token rides the fragment, never sent in a request line), and call the API.

import { keepOfflineCopy } from './offline-copies';
import { parseMapPath } from './map-path';
import { scopeOfToken } from '../../shared/token-scope.mjs';

export type Mode = 'capture' | 'admin' | 'view' | 'record';

export interface Ctx {
  id: string;
  mode: Mode;
  token: string;
  recordId?: string;
}

export function parseCtx(): Ctx | null {
  const token = location.hash.replace(/^#/, '');
  const p = parseMapPath(location.pathname);
  if (!p) return null;
  if (p.recordId) return { id: p.id, mode: 'record', token, recordId: p.recordId };
  let mode: Mode = 'capture';
  const scope = scopeOfToken(token);
  if (p.page === 'admin' || scope === 'admin') mode = 'admin';
  else if (p.page === 'view' || scope === 'view') mode = 'view';
  return { id: p.id, mode, token };
}

/** How long a request with a small body waits for the server before giving up. */
export const REQUEST_TIMEOUT_MS = 20_000;
/** Upload speed assumed for a body (a weak 3G signal), so a big one gets longer. */
const SLOW_UPLOAD_BYTES_PER_S = 25_000;
/** Said when a request gives up waiting: the caller treats it as no connection. */
export const NO_REPLY = 'No reply from the server in time. Check your signal and try again.';

/** How long a request carrying `bytes` of body may take. */
export const requestTimeoutMs = (bytes: number): number =>
  REQUEST_TIMEOUT_MS + Math.ceil((Math.max(0, bytes) / SLOW_UPLOAD_BYTES_PER_S) * 1000);

function bodyBytes(body: BodyInit | null | undefined): number {
  if (typeof body === 'string') return body.length * 3; // at most 3 UTF-8 bytes per UTF-16 unit
  if (body instanceof ArrayBuffer || ArrayBuffer.isView(body)) return body.byteLength;
  if (typeof Blob !== 'undefined' && body instanceof Blob) return body.size;
  return 0;
}

/** A signal that aborts after `ms`, or when the caller's own signal does. Built
 *  by hand: AbortSignal.any/timeout are missing on older phones (Safari < 16/17). */
function deadline(ms: number, outer?: AbortSignal | null): { signal: AbortSignal; timedOut: () => boolean } {
  const ctl = new AbortController();
  let late = false;
  const timer = setTimeout(() => { late = true; ctl.abort(new DOMException(NO_REPLY, 'TimeoutError')); }, ms);
  const stop = (): void => { clearTimeout(timer); ctl.abort(outer?.reason); };
  if (outer?.aborted) stop();
  else outer?.addEventListener('abort', stop, { once: true });
  return { signal: ctl.signal, timedOut: () => late };
}

/** One call to collect's API. Gives up after `timeoutMs` (by default longer for
 *  a bigger body), throwing NO_REPLY, so a stalled connection never hangs a send. */
export async function api(path: string, token: string, init?: RequestInit, timeoutMs = requestTimeoutMs(bodyBytes(init?.body))): Promise<Response> {
  const headers = new Headers(init?.headers);
  if (token) headers.set('authorization', `Bearer ${token}`);
  if (init?.body && !headers.has('content-type')) headers.set('content-type', 'application/json');
  const d = deadline(timeoutMs, init?.signal);
  try {
    return await fetch(`/api/collect/v1${path}`, { ...init, headers, signal: d.signal });
  } catch (e) {
    throw d.timedOut() ? new Error(NO_REPLY) : e;
  }
}

/** A server's refusal, with its HTTP status so the page can explain it. */
export class ApiError extends Error {
  /** The whole reply (e.g. attempt_id, or how many rows an import added before failing). */
  constructor(message: string, readonly status: number, readonly body: Record<string, unknown> = {}) {
    super(message);
    this.name = 'ApiError';
  }
}

// The JSON body of a response, or its error message thrown.
async function readJson<T>(res: Response): Promise<T> {
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError((body as { error?: string }).error || `HTTP ${res.status}`, res.status, body as Record<string, unknown>);
  return body as T;
}

/** Why a turned-off (or wrong) link was refused, as a clause: a point that
 *  couldn't be sent shows it as "Couldn't save: <reason>.". */
export const LINK_OFF_REASON =
  "this collect link no longer works (the map's owner may have turned it off or deleted the map), so ask the person who shared it for a new link";
/** The same reason as a sentence of its own, for a map that won't open. */
export const LINK_OFF = `${LINK_OFF_REASON[0].toUpperCase()}${LINK_OFF_REASON.slice(1)}.`;

/** Why a map couldn't open, in plain words. The server answers 401 for a turned-off
 *  link and for a map that doesn't exist alike, so it never reveals which maps exist. */
export function loadErrorText(e: unknown): string {
  if (e instanceof ApiError && e.status === 401) return LINK_OFF;
  return (e as Error)?.message || 'Something went wrong.';
}

export async function apiJson<T = unknown>(path: string, token: string, init?: RequestInit, timeoutMs?: number): Promise<T> {
  return readJson<T>(await api(path, token, init, timeoutMs));
}

/** How long a load waits for the network before using the copy on the phone. */
export const NETWORK_WAIT_MS = 3500;

// For opening a map with no signal: keeps a copy of each successful load and
// returns it when the request can't be made at all (fetch throws), or when it
// takes longer than NETWORK_WAIT_MS (a stalled connection; the request carries
// on and refreshes the copy for next time). A real answer from the server in
// time, such as a link that was turned off, is never masked.
export async function jsonWithOfflineCopy<T>(
  key: string, request: () => Promise<Response>, store: Storage, maxChars = Infinity,
): Promise<{ data: T; offline: boolean }> {
  const saved = (): string | null => { try { return store.getItem(key); } catch { return null; } };
  const keep = async (res: Response): Promise<T> => {
    const data = await readJson<T>(res);
    const copy = JSON.stringify(data);
    // Too big to keep: drop any older copy too, so offline never shows an outdated one as current.
    if (copy.length > maxChars) { try { store.removeItem(key); } catch { /* blocked storage */ } }
    else keepOfflineCopy(store, key, copy);
    return data;
  };
  const fresh = request().then(keep);
  const have = saved();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const slow = have === null ? null : new Promise<'slow'>((r) => { timer = setTimeout(() => r('slow'), NETWORK_WAIT_MS); });
  try {
    const first = await (slow ? Promise.race([fresh, slow]) : fresh);
    if (first !== 'slow') return { data: first as T, offline: false };
    fresh.catch(() => {}); // carries on in the background; a late refusal changes nothing
    return { data: JSON.parse(have!) as T, offline: true };
  } catch (e) {
    if (e instanceof ApiError) throw e;
    if (have !== null) return { data: JSON.parse(have) as T, offline: true };
    throw new Error("You're offline, and this map hasn't been opened on this device with a connection yet.");
  } finally {
    clearTimeout(timer);
  }
}
