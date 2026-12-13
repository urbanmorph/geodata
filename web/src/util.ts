export { escapeHtml } from '../../shared/format.mjs';

/** The reader asked for less motion (prefers-reduced-motion: reduce). */
export function reducedMotion(): boolean {
  return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/** Smooth scrolling, unless the reader asked for less motion. */
export function scrollBehavior(): ScrollBehavior {
  return reducedMotion() ? 'auto' : 'smooth';
}

/** Start a browser download of `href` (a URL or object URL) as `filename`. */
export function downloadHref(href: string, filename: string, doc: Document = document): void {
  const a = doc.createElement('a');
  a.href = href;
  a.download = filename;
  a.rel = 'noopener';
  doc.body.appendChild(a);
  a.click();
  a.remove();
}

/** Download a Blob as `filename`. The object URL is revoked later so Safari
 *  has time to start the download. */
export function triggerDownload(blob: Blob, filename: string, doc: Document = document): void {
  const url = URL.createObjectURL(blob);
  downloadHref(url, filename, doc);
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

/** Show `text` on a label for `ms`, then put back `original` (its text now, by
 *  default). An empty original is left as is. */
export function flashLabel(
  el: { textContent: string | null },
  text: string,
  ms: number,
  original: string | null = el.textContent,
): void {
  el.textContent = text;
  setTimeout(() => { if (original) el.textContent = original; }, ms);
}

/** Shown when an API call took longer than its limit. */
export const TIMEOUT_MESSAGE = 'This is taking too long. Check your connection and try again.';

/** True for the error fetchWithTimeout gives when its limit ran out. */
export function isTimeout(e: unknown): boolean {
  return typeof e === 'object' && e !== null && (e as { name?: unknown }).name === 'TimeoutError';
}

/**
 * fetch for API calls and small JSON: gives up after `ms` (the headers and the
 * body both count), so a stalled connection ends in TIMEOUT_MESSAGE instead of
 * a spinner that never stops. A caller's own signal still aborts it (as an
 * AbortError, not a timeout). Not for large downloads, which may rightly take
 * longer. Like AbortSignal.timeout combined with AbortSignal.any, written out
 * so older Safari (no AbortSignal.any) gets it too.
 */
export async function fetchWithTimeout(input: string, init: RequestInit = {}, ms = 15000): Promise<Response> {
  const ctrl = new AbortController();
  const outer = init.signal;
  const timeout = new DOMException(TIMEOUT_MESSAGE, 'TimeoutError');
  const timer = setTimeout(() => ctrl.abort(timeout), ms);
  const passOn = () => ctrl.abort(outer?.reason);
  if (outer?.aborted) passOn();
  else outer?.addEventListener('abort', passOn, { once: true });
  // On success the timer stays armed until `ms`, so a body that stalls after
  // the headers is cut off too; aborting a finished response does nothing.
  try {
    return await fetch(input, { ...init, signal: ctrl.signal });
  } catch (e) {
    clearTimeout(timer);
    outer?.removeEventListener('abort', passOn);
    // An older browser rejects with a bare AbortError, not the reason given.
    throw ctrl.signal.reason === timeout ? timeout : e;
  }
}
