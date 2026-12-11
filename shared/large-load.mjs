// When opening a map means downloading one whole file (a layer with no map
// tiles), and that file is large or slow on this connection, the reader is told
// before they click and asked before it loads. One rule for every layer, never
// a per-layer list (owner, 2026-11-18). Used by the build (/layers rows,
// community cards) and the browser (web/src/large-load.ts).
import { escapeHtml, fmtBytes, fmtInt } from './format.mjs';

export const LARGE_BYTES = 20 * 1024 * 1024;
export const SLOW_SECONDS = 8;

/** Size and, when the speed is known (Mbps), the time a whole-file load would take. */
export function loadCost(bytes, downlinkMbps) {
  if (!bytes) return { bytes: null, seconds: null, large: false };
  const seconds = downlinkMbps ? (bytes * 8) / (downlinkMbps * 1e6) : null;
  return { bytes, seconds, large: bytes > LARGE_BYTES || (seconds !== null && seconds > SLOW_SECONDS) };
}

/** Bytes the map must download whole to show a layer, or null when it has tiles. */
export function wholeFileBytes(layer) {
  if (layer?.pmtiles?.url) return null;
  return layer?.geojson?.url ? (layer.geojson.bytes ?? null) : null;
}

export const LARGE_VIEW_LABEL = 'View large map';
// Hourglass: slow to open. Stroke follows the text colour; decorative (the label says it).
export const LARGE_ICON = '<svg class="large-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
  'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
  '<path d="M6 2h12M6 22h12M7 2c0 5 10 5 10 10S7 17 7 22M17 2c0 5-10 5-10 10s10 5 10 10"/></svg>';
export const largeViewNote = (bytes) => `Loads one ${fmtBytes(bytes)} file in full`;

/** The View map link. A whole-file layer carries its size (data-load-bytes) so the
 *  page can apply the speed rule; over the size rule it gets its own label and style
 *  (the last class in `cls`, plus "--large"). */
export function viewMapLink(href, bytes, cls, label) {
  const big = loadCost(bytes).large;
  const attrs = bytes ? ` data-load-bytes="${bytes}"` : '';
  if (!big) return `<a href="${escapeHtml(href)}" class="${cls}"${attrs}>${escapeHtml(label)}</a>`;
  const note = largeViewNote(bytes);
  return `<a href="${escapeHtml(href)}" class="${cls} ${cls.split(' ').pop()}--large"${attrs} title="${escapeHtml(note)}" ` +
    `aria-label="${escapeHtml(`${LARGE_VIEW_LABEL}: ${note.charAt(0).toLowerCase()}${note.slice(1)}`)}">${LARGE_ICON}${LARGE_VIEW_LABEL}</a>`;
}

/** A text link to a map (e.g. an alternate source): over the size rule it keeps its
 *  text and gains the hourglass, with the size in its title and accessible name. */
export function inlineMapLink(href, bytes, text) {
  if (!loadCost(bytes).large) return `<a href="${escapeHtml(href)}">${escapeHtml(text)}</a>`;
  const note = largeViewNote(bytes);
  return `<a href="${escapeHtml(href)}" class="link--large" data-load-bytes="${bytes}" title="${escapeHtml(note)}" ` +
    `aria-label="${escapeHtml(`${text}: ${note.charAt(0).toLowerCase()}${note.slice(1)}`)}">${LARGE_ICON}${escapeHtml(text)}</a>`;
}

// Filter & export (owner, 2026-11-18): a layer whose parquet is over this is
// filtered and exported by the API (/api/v1/layers/{id}/query and /export);
// the browser never opens its parquet. Smaller layers are filtered in the
// browser with DuckDB-WASM, which reads the whole file into the tab: a 2.3 GB
// parquet crashed it. One rule for every layer.
export const LARGE_FILTER_BYTES = 100 * 1024 * 1024;

// Most rows, and most estimated bytes, one filtered export returns (the panel
// and the API share them). The byte cap keeps a wide or detailed layer's
// export within what one Worker request can stream.
export const FILTER_EXPORT_MAX_ROWS = 50_000;
export const FILTER_EXPORT_MAX_BYTES = 100 * 1024 * 1024;

/** Whether the Filter panel uses the API for this layer (size known and over the line). */
export function usesServerFilter(layer) {
  const bytes = layer?.parquet?.bytes;
  return typeof bytes === 'number' && bytes > LARGE_FILTER_BYTES;
}

// Most uncompressed geometry one GeoJSON/KML filtered export may stream
// through (the API's shape decoding; panel and API share it). Streaming a
// 105 MB groundwater prospect page took 0.6 to 0.75 s of CPU (140 to 180 MB/s,
// Node on an M-series Mac, 18 Nov 2026); a request has 30 s of CPU (Workers
// Paid default; wrangler.toml sets no limits). 1 GB is about 7 s at that rate,
// so a server CPU twice as slow still leaves half the budget for the rest.
export const FILTER_EXPORT_MAX_SHAPE_BYTES = 1024 * 1024 * 1024;

// GeoJSON/KML filtered exports from the API (kill switch). Paused 18 Nov 2026
// when production cut the streams off after the opening line (decoding a
// whole ~100 MB geometry page per read ran a 128 MB Worker out of memory);
// back on once shapes were streamed and decoded per matching row only.
export const SERVER_SHAPE_EXPORT = true;

/** The export formats by name, as the cap messages and the panel say them. */
export const EXPORT_FORMAT_LABEL = Object.freeze({ geojson: 'GeoJSON', kml: 'KML', csv: 'CSV' });

const mb = (n) => `${fmtInt(Math.round(n / (1024 * 1024)))} MB`;

/** Above an export cap (rows, estimated bytes, or for GeoJSON/KML the shape
 *  decoding): what to say instead of exporting, null when the export may go
 *  ahead. One wording for the API's 400 and the Filter panel; `instead` says
 *  where to go (narrow the filter, the layer's files). */
export function exportCapMessage({
  n, bytes, fmt, shapeBytes = 0, instead,
  maxRows = FILTER_EXPORT_MAX_ROWS, maxBytes = FILTER_EXPORT_MAX_BYTES, maxShapeBytes = FILTER_EXPORT_MAX_SHAPE_BYTES,
}) {
  const match = `${fmtInt(n)} ${n === 1 ? 'row matches' : 'rows match'}`;
  if (n > maxRows) return `${match}: more than this export's ${fmtInt(maxRows)}. ${instead}`;
  if (bytes > maxBytes) {
    return `${match}, an estimated ${mb(bytes)} as ${EXPORT_FORMAT_LABEL[fmt]}: more than this export's ${mb(maxBytes)}. ${instead}`;
  }
  if (fmt !== 'csv' && shapeBytes > maxShapeBytes) {
    return `${match}, spread over too much of this layer to export their shapes in one go. ${instead} Or export CSV (each row with its centre point).`;
  }
  return null;
}
