// Credits a curated layer can carry besides its sources: who requested it (asked for it to be made; free) and
// who supports it (from Rs 1,000 a layer for a year, more if it is worth more to them; any number of supporters per layer, owner
// 2026-12-04). Both leave the layer open to everyone.
//
// A requested layer: someone asked for it, bharatlas curated it, and it is open to everyone. The list row says
// "Requested by <name>"; the About panel says "Curated by bharatlas at the request of <name>". Every
// non-community layer is curated by bharatlas, so a layer no one requested carries no credit line at all.
// A requested layer follows the usual licence policy (requests are free, owner 2026-12-05): it may be
// non-commercial, labelled like any other. A supported layer is open for any use and curated:
// supportedLayersThatAreNotOpen is the check (catalog test, and the pipeline refuses to register one).
import { escapeHtml as esc } from './format.mjs';
import { layerIsNonCommercial } from './licences.mjs';

// The form lives on /take-part, one card per kind; the hash picks the card.
export const REQUEST_URL = '/take-part#request';
export const SUPPORT_URL = '/take-part#support';
/** What keeping one layer current costs a year (Rs): the docs, the About panel and one support pick. */
export const SUPPORT_COST = 1000;

/** The request form, with a search that found nothing filled in. */
export function requestLayerUrl(q) {
  const t = String(q ?? '').trim();
  return t ? `/take-part?q=${encodeURIComponent(t)}#request` : REQUEST_URL;
}

/** The Contribute page, with a search that found nothing as the layer's name (its name field holds 120). */
export const CONTRIBUTE_URL = '/preview';
const CONTRIBUTE_NAME_MAX = 120;
export function contributeUrl(q) {
  const t = String(q ?? '').trim().slice(0, CONTRIBUTE_NAME_MAX);
  return t ? `${CONTRIBUTE_URL}?name=${encodeURIComponent(t)}` : CONTRIBUTE_URL;
}

/** The name contributeUrl put in a page's query string (location.search), or ''. */
export function contributeNameFrom(search) {
  return (new URLSearchParams(search).get('name') ?? '').trim().slice(0, CONTRIBUTE_NAME_MAX);
}

/** What a search that finds nothing offers, in order: add the data (for someone who has it), or request it. */
export function noMatchOffers(q) {
  return [
    { href: contributeUrl(q), label: 'Have this data? Add it', hint: "Share your file, it's credited to you" },
    { href: requestLayerUrl(q), label: 'Request this layer', hint: 'Free; we check it can be built' },
  ];
}

// An organisation may add a link (https only) and a logo. The logo is an SVG we host in
// web/public/requesters/, never loaded from the requester's site, and it sets its own dark-mode fill.
const LOGO = /^\/requesters\/[a-z0-9-]+\.svg$/;
const str = (v) => (typeof v === 'string' ? v.trim() : '');

/** { name, line, url, logo } for a requested layer (each of line, url, logo '' when not given), or null.
 *  A requester who gave no name for the credit is `{ anonymous: true }`: still a request (it is listed and
 *  sorted like one), credited as plain "Requested". */
export function requestedBy(layer) {
  const r = layer?.requested_by;
  const name = str(r?.name);
  if (!name && r?.anonymous === true) return { name: '', line: '', url: '', logo: '', anonymous: true };
  if (!name) return null;
  const url = str(r.url);
  const logo = str(r.logo);
  return { name, line: str(r.line), url: /^https:\/\/[^\s"<>]+$/.test(url) ? url : '', logo: LOGO.test(logo) ? logo : '' };
}

/** Today's date in India (the support term's dates are Indian dates), as YYYY-MM-DD. */
const indiaDate = (now) => new Date(now.getTime() + 5.5 * 3600e3).toISOString().slice(0, 10);

/** The layer's supporters whose year still lasts (until is its last day, an Indian date), each
 *  { name, url, until } (url '' when not given); [] when none. Supporters get a name and a link, no logo. */
export function supportedBy(layer, now = new Date()) {
  const list = Array.isArray(layer?.supported_by) ? layer.supported_by : [];
  const today = indiaDate(now);
  return list.flatMap((s) => {
    const name = str(s?.name);
    const until = str(s?.until);
    if (!name || !/^\d{4}-\d{2}-\d{2}$/.test(until) || until < today) return [];
    const url = str(s.url);
    return [{ name, url: /^https:\/\/[^\s"<>]+$/.test(url) ? url : '', until }];
  });
}

/** "Requested by X" or "Supported by X" (as it stands now), for the list row and the strip. */
function credits(layer, now) {
  const r = requestedBy(layer);
  const s = supportedBy(layer, now);
  return [r && (r.name ? `Requested by ${r.name}` : 'Requested'),
    s.length && `Supported by ${s.map((x) => x.name).join(', ')}`].filter(Boolean);
}

/** The list row's tags, or '' when no one requested or supports the layer. */
export function requestedByTagHtml(layer, now = new Date()) {
  return credits(layer, now).map((c) => `<span class="badge req-badge">${esc(c)}</span>`).join('');
}

/** The About panel's credit block, or ''. */
export function requestedByAboutHtml(layer) {
  const r = requestedBy(layer);
  if (!r) return '';
  if (r.anonymous) return '<div class="about-panel__req"><p class="about-panel__req-who">Curated by bharatlas on request</p></div>';
  // The link is paid for, so it is marked sponsored. The name already says who, so the logo is decorative
  // (alt="") and not a second link to the same place.
  const who = r.url ? `<a href="${esc(r.url)}" target="_blank" rel="sponsored noopener">${esc(r.name)}</a>` : esc(r.name);
  return `<div class="about-panel__req">` +
    (r.logo ? `<img class="about-panel__req-logo" src="${esc(r.logo)}" alt="" height="24" loading="lazy">` : '') +
    `<p class="about-panel__req-who">Curated by bharatlas at the request of <span class="about-panel__req-name">${who}</span></p>` +
    (r.line ? `<p class="about-panel__req-line">${esc(r.line)}</p>` : '') + `</div>`;
}

/** The About panel's line naming who supports the layer now, or '' (no one, or every year has ended). */
export function supportedByAboutHtml(layer, now = new Date()) {
  const s = supportedBy(layer, now);
  if (!s.length) return '';
  const who = s.map((x) => (x.url ? `<a href="${esc(x.url)}" target="_blank" rel="sponsored noopener">${esc(x.name)}</a>` : esc(x.name)));
  return `<div class="about-panel__req"><p class="about-panel__req-who">Supported by ` +
    `<span class="about-panel__req-name">${who.join(', ')}</span></p></div>`;
}

/** The About panel's support line: an invitation (from Rs 1,000 a year, an experiment, not a fee) and a link that opens the form with the layer picked, on
 *  any open, curated layer (supported or not: anyone can add support); '' on a non-commercial or community one. */
export function supportLinkHtml(layer) {
  if (!layer?.id || layerIsNonCommercial(layer) || layer.provenance === 'community') return '';
  return '<p class="about-panel__support">Does this layer matter to you? ' +
    `<a href="/take-part?support=${encodeURIComponent(layer.id)}#support">Support it</a>, ` +
    `from Rs ${SUPPORT_COST.toLocaleString('en-IN')} a year.</p>`;
}

/** /layers opens with the requested layers: each opens its map, with who asked. '' when none.
 *  labelOf gives a layer's title (the catalog's level label); the layer's name, then id, otherwise. */
export function requestedStripHtml(layers, labelOf = (l) => l.name || l.id, now = new Date()) {
  // supported first, then requested; newest first within each, by the first published date (owner, 2026-12-09).
  // The sort is stable, so layers published together keep their catalog order.
  const newest = (ls) => [...ls].sort((a, b) => str(b.fetched_at).localeCompare(str(a.fetched_at)));
  const items = [...newest((layers || []).filter((l) => supportedBy(l, now).length)),
    ...newest((layers || []).filter((l) => !supportedBy(l, now).length && requestedBy(l)))];
  if (!items.length) return '';
  const title = items.some((l) => supportedBy(l, now).length) ? 'Requested and supported layers' : 'Requested layers';
  return `<section class="req-strip" id="requested" aria-labelledby="requested-title">` +
    `<h2 class="req-strip__title" id="requested-title">${title}</h2><div class="req-strip__list">` +
    items.map((l) => `<a class="req-strip__item" href="/view/${esc(l.id)}"><span class="req-strip__name">${esc(labelOf(l))}</span>` +
      `<span class="req-strip__by">${esc(credits(l, now).join(' · '))}</span></a>`).join('') +
    `</div></section>`;
}

/** A theme's levels in the owner's pecking order (2026-12-09): those holding a supported layer, then a requested
 *  one, then the rest, stable within each, so supported and requested layers are never folded away. */
export function requestedFirst(levels, byLevel, now = new Date()) {
  const rank = (lvl) => {
    const ls = byLevel[lvl] || [];
    return ls.some((l) => supportedBy(l, now).length) ? 0 : ls.some((l) => requestedBy(l)) ? 1 : 2;
  };
  return [0, 1, 2].flatMap((r) => levels.filter((lvl) => rank(lvl) === r));
}

/** Ids of supported layers (any term, past or present) that are non-commercial or a community layer: must
 *  always be empty. Support needs sources that allow any use, and a community layer belongs to its author. */
export function supportedLayersThatAreNotOpen(layers) {
  const supported = (l) => Array.isArray(l?.supported_by) && l.supported_by.some((x) => str(x?.name));
  return (layers || []).filter((l) => supported(l) && (layerIsNonCommercial(l) || l.provenance === 'community'))
    .map((l) => l.id);
}
