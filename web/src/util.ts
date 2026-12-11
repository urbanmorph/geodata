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
