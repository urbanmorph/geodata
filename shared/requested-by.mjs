// Credits a curated layer can carry besides its sources: who requested it (paid for it to be made) and who
// supports it (pays, for a term, to keep it refreshed and fixed). Both leave the layer open to everyone.
//
// A requested layer: someone asked for it (and paid for the curation), bharatlas curated it, and it is
// open to everyone. The list row says "Requested by <name>"; the About panel says "Curated by bharatlas at
// the request of <name>". Every non-community layer is curated by bharatlas, so a layer no one requested
// carries no credit line at all. A requested layer is paid work, so it never uses sources licensed for
// non-commercial use only: requestedLayersThatAreNonCommercial is the check (catalog test, and the
// pipeline refuses to register one).
import { escapeHtml as esc } from './format.mjs';
import { layerIsNonCommercial } from './licences.mjs';

export const REQUEST_URL = '/docs#request';
export const SUPPORT_URL = '/docs#support';

/** The request form, with a search that found nothing filled in. */
export function requestLayerUrl(q) {
  const t = String(q ?? '').trim();
  return t ? `/docs?q=${encodeURIComponent(t)}#request` : REQUEST_URL;
}

// An organisation may add a link (https only) and a logo. The logo is an SVG we host in
// web/public/requesters/, never loaded from the requester's site, and it sets its own dark-mode fill.
const LOGO = /^\/requesters\/[a-z0-9-]+\.svg$/;
const str = (v) => (typeof v === 'string' ? v.trim() : '');

/** { name, line, url, logo } for a requested layer (each of line, url, logo '' when not given), or null. */
export function requestedBy(layer) {
  const r = layer?.requested_by;
  const name = str(r?.name);
  if (!name) return null;
  const url = str(r.url);
  const logo = str(r.logo);
  return { name, line: str(r.line), url: /^https:\/\/[^\s"<>]+$/.test(url) ? url : '', logo: LOGO.test(logo) ? logo : '' };
}

/** Today's date in India (the support term's dates are Indian dates), as YYYY-MM-DD. */
const indiaDate = (now) => new Date(now.getTime() + 5.5 * 3600e3).toISOString().slice(0, 10);

/** { name, line, url, logo, until } while a supported layer's term lasts (until is its last day), or null. */
export function supportedBy(layer, now = new Date()) {
  const s = layer?.supported_by;
  const name = str(s?.name);
  const until = str(s?.until);
  if (!name || !/^\d{4}-\d{2}-\d{2}$/.test(until) || until < indiaDate(now)) return null;
  const url = str(s.url);
  const logo = str(s.logo);
  return { name, line: str(s.line), url: /^https:\/\/[^\s"<>]+$/.test(url) ? url : '', logo: LOGO.test(logo) ? logo : '', until };
}

/** "Requested by X" or "Supported by X" (as it stands now), for the list row and the strip. */
function credits(layer, now) {
  const r = requestedBy(layer);
  const s = supportedBy(layer, now);
  return [r && `Requested by ${r.name}`, s && `Supported by ${s.name}`].filter(Boolean);
}

/** The list row's tags, or '' when no one requested or supports the layer. */
export function requestedByTagHtml(layer, now = new Date()) {
  return credits(layer, now).map((c) => `<span class="badge req-badge">${esc(c)}</span>`).join('');
}

/** The About panel's credit block, or ''. */
export function requestedByAboutHtml(layer) {
  const r = requestedBy(layer);
  if (!r) return '';
  // The link is paid for, so it is marked sponsored. The name already says who, so the logo is decorative
  // (alt="") and not a second link to the same place.
  const who = r.url ? `<a href="${esc(r.url)}" target="_blank" rel="sponsored noopener">${esc(r.name)}</a>` : esc(r.name);
  return `<div class="about-panel__req">` +
    (r.logo ? `<img class="about-panel__req-logo" src="${esc(r.logo)}" alt="" height="24" loading="lazy">` : '') +
    `<p class="about-panel__req-who">Curated by bharatlas at the request of <span class="about-panel__req-name">${who}</span></p>` +
    (r.line ? `<p class="about-panel__req-line">${esc(r.line)}</p>` : '') +
    `<p class="about-panel__req-link"><a href="${REQUEST_URL}">Request a layer like this</a></p></div>`;
}

/** The About panel's block for a supported layer, or '' (none, or its term has ended). */
export function supportedByAboutHtml(layer, now = new Date()) {
  const s = supportedBy(layer, now);
  if (!s) return '';
  const who = s.url ? `<a href="${esc(s.url)}" target="_blank" rel="sponsored noopener">${esc(s.name)}</a>` : esc(s.name);
  return `<div class="about-panel__req">` +
    (s.logo ? `<img class="about-panel__req-logo" src="${esc(s.logo)}" alt="" height="24" loading="lazy">` : '') +
    `<p class="about-panel__req-who">Supported by <span class="about-panel__req-name">${who}</span></p>` +
    (s.line ? `<p class="about-panel__req-line">${esc(s.line)}</p>` : '') +
    `<p class="about-panel__req-link"><a href="${SUPPORT_URL}">Support a layer</a></p></div>`;
}

/** The way to support a layer from its About panel: on an open, curated layer no one supports now, a link that
 *  opens the form with the layer picked; '' otherwise (supported, non-commercial or a community layer). */
export function supportLinkHtml(layer, now = new Date()) {
  if (!layer?.id || supportedBy(layer, now) || layerIsNonCommercial(layer) || layer.provenance === 'community') return '';
  return `<p class="about-panel__support"><a href="/docs?support=${encodeURIComponent(layer.id)}#support">Support this layer</a></p>`;
}

/** /layers opens with the requested layers: each opens its map, with who asked. '' when none.
 *  labelOf gives a layer's title (the catalog's level label); the layer's name, then id, otherwise. */
export function requestedStripHtml(layers, labelOf = (l) => l.name || l.id, now = new Date()) {
  const items = (layers || []).filter((l) => credits(l, now).length);
  if (!items.length) return '';
  const title = items.some((l) => supportedBy(l, now)) ? 'Requested and supported layers' : 'Requested layers';
  return `<section class="req-strip" id="requested" aria-labelledby="requested-title">` +
    `<h2 class="req-strip__title" id="requested-title">${title}</h2><div class="req-strip__list">` +
    items.map((l) => `<a class="req-strip__item" href="/view/${esc(l.id)}"><span class="req-strip__name">${esc(labelOf(l))}</span>` +
      `<span class="req-strip__by">${esc(credits(l, now).join(' · '))}</span></a>`).join('') +
    `</div></section>`;
}

/** A theme's levels with those holding a requested layer first (stable otherwise), so they are never folded away. */
export function requestedFirst(levels, byLevel, now = new Date()) {
  const asked = (lvl) => (byLevel[lvl] || []).some((l) => credits(l, now).length);
  return [...levels.filter(asked), ...levels.filter((lvl) => !asked(lvl))];
}

/** Ids of requested layers that are non-commercial (licence or flag): must always be empty. */
export function requestedLayersThatAreNonCommercial(layers) {
  return (layers || []).filter((l) => requestedBy(l) && layerIsNonCommercial(l)).map((l) => l.id);
}

/** Ids of requested or supported layers (any term, past or present) that are non-commercial or a community
 *  layer: must always be empty. Paid credit needs sources that allow any use, and a community layer belongs
 *  to its author. */
export function creditedLayersThatAreNotOpen(layers) {
  const credited = (l) => str(l?.requested_by?.name) || str(l?.supported_by?.name);
  return (layers || []).filter((l) => credited(l) && (layerIsNonCommercial(l) || l.provenance === 'community'))
    .map((l) => l.id);
}
