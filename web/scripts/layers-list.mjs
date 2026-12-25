// The /layers page: the requested layers, then every theme once. A theme opens to its layers in up to three
// labelled parts, on the ground, below ground and in the air (owner, 2026-12-25: "Water" twice, once under each
// place, was confusing). Pure: the build (prerender) hands in the layers, tests/layers-page checks the page.
// src/layers.ts opens, closes and filters what this writes.
import { escapeHtml as esc, fmtInt, plural } from '../../shared/format.mjs';
import { NC_LABEL, layerIsNonCommercial } from '../../shared/licences.mjs';
import { inlineMapLink, largeMapAttrs, largeMapTag, wholeFileBytes } from '../../shared/large-load.mjs';
import { REALMS } from '../../shared/realms.mjs';
import { requestedByTagHtml, requestedLayers, supportedBy } from '../../shared/requested-by.mjs';

/** The parts of a theme in page order: most layers are on the ground. */
export const PARTS = ['ground', 'below', 'air'].map((id) => REALMS.find((r) => r.id === id));

// A part this long shows its first few when the theme has another part, so that part is in sight too.
const LONG_PART = 10;
const PART_SHOWN = 8;
const REQUESTED_SHOWN = 4; // two on a phone (the template)
const EXAMPLES = 4;

const ncBadge = `<span class="badge lic-badge lic-badge--nc">${NC_LABEL}</span>`;
const lineOf = (...facts) => facts.filter(Boolean).join(', ');

/** What a link to a layer says under its name. */
const inside = (it) => `<span class="lyr__name">${esc(it.name)}</span>` +
  (it.facts ? `<span class="lyr__facts">${esc(it.facts)}</span>` : '') +
  (it.tags ? `<span class="lyr__tags">${it.tags}</span>` : '');

/** One curated entry: a level's primary layer, and its other sources (`others`) as links of their own. */
export function curatedItem({ level, label, count, primary, others }) {
  const bytes = wholeFileBytes(primary);
  return {
    id: primary.id, anchor: level, n: 1 + others.length, name: label, href: `/view/${primary.id}`,
    facts: lineOf(count, primary.source),
    attrs: largeMapAttrs(bytes),
    tags: requestedByTagHtml(primary) + (layerIsNonCommercial(primary) ? ncBadge : '') + largeMapTag(bytes),
    alts: others.map((l) => inlineMapLink(`/view/${l.id}`, wholeFileBytes(l), l.source) + (layerIsNonCommercial(l) ? ` ${ncBadge}` : '')),
  };
}

/** One community entry: it opens the layer's own page, which has its map, download and Useful button. */
export function communityItem(s) {
  return {
    id: s.id, anchor: '', n: 1, name: s.name, href: `/c/${s.id}`,
    facts: lineOf(s.feature_count != null && `${fmtInt(s.feature_count)} features`, s.attribution),
    attrs: '', tags: '<span class="badge">Community</span>', alts: [],
  };
}

const itemHtml = (it, more) =>
  `<li class="lyr${more ? ' lyr--more' : ''}"${it.anchor ? ` id="${esc(it.anchor)}"` : ''} data-id="${esc(it.id)}" data-layers="${it.n}">` +
  `<a class="lyr__a" href="${esc(it.href)}"${it.attrs}>${inside(it)}</a>` +
  (it.alts.length ? `<p class="lyr__alts">Also from ${it.alts.map((a, i) => `<span class="lyr__alt">${a}${i < it.alts.length - 1 ? ',' : ''}</span>`).join(' ')}</p>` : '') + '</li>';

export const layersIn = (items) => items.reduce((n, it) => n + it.n, 0);

/** The items of `parts` ([{ realm, items }]) in page order: the order of the search index. */
export const itemsOf = (parts) => parts.flatMap((p) => p.items);

/** One theme: a row with its symbol, name, first layers and count, which opens to its parts. `notes` adds a
 *  line of HTML under a part's heading, by realm. */
export function themeSection({ id, label, glyph, parts, notes = {} }) {
  const all = itemsOf(parts);
  const split = parts.length > 1 ? parts.map((p) => `${layersIn(p.items)} ${p.realm.name.toLowerCase()}`).join(', ') : '';
  const partHtml = ({ realm, items }) => {
    const n = layersIn(items);
    const cut = parts.length > 1 && items.length > LONG_PART;
    return `<section class="part" id="${realm.id}-${esc(id)}" data-realm="${realm.id}">` +
      `<div class="part__head"><h3 class="part__title">${esc(realm.name)}</h3><p class="part__n">${plural(n, 'layer')}</p>${notes[realm.id] ?? ''}</div>` +
      `<div><ul class="part__list">${items.map((it, i) => itemHtml(it, cut && i >= PART_SHOWN)).join('\n')}</ul>` +
      (cut ? `<button type="button" class="link-btn" data-show-more>Show all ${n}</button>` : '') + '</div></section>';
  };
  return `<section class="theme" id="${esc(id)}" data-category="${esc(id)}">
    <h2 class="theme__title"><button type="button" class="theme__toggle" aria-expanded="false" aria-controls="${esc(id)}-layers">${glyph}
      <span class="theme__label"><span class="theme__name">${esc(label)}</span><span class="theme__eg" aria-hidden="true">${esc(all.slice(0, EXAMPLES).map((it) => it.name).join(', '))}</span></span>
      <span class="theme__count"><span class="theme__n">${layersIn(all)}</span><span class="theme__split">${split}</span></span></button></h2>
    <div class="theme__body" id="${esc(id)}-layers">${parts.map(partHtml).join('\n')}</div>
  </section>`;
}

/** The requested (and supported) layers that open the page, filled from the catalogue: supported first, then the
 *  newest. `itemFor(layer)` gives a layer's entry, `glyphFor(layer)` its theme's symbol. '' when there are none. */
export function requestedBox(layers, itemFor, glyphFor, now = new Date()) {
  const asked = requestedLayers(layers, now);
  if (!asked.length) return '';
  const title = asked.some((l) => supportedBy(l, now).length) ? 'Requested and supported by people' : 'Requested by people';
  const more = asked.length > REQUESTED_SHOWN
    ? `<button type="button" class="link-btn" data-req-more aria-expanded="false">Show all ${asked.length}</button>` : '';
  return `<section class="req" id="requested" aria-labelledby="requested-title"><div class="req__head"><h2 class="req__title" id="requested-title">${title}</h2>${more}</div>
    <ul class="req__list">${asked.map((l, i) => {
      const it = itemFor(l);
      return `<li${i >= REQUESTED_SHOWN ? ' class="req--more"' : ''}><a class="req__a" href="${esc(it.href)}"${it.attrs}>${glyphFor(l)}<span>${inside(it)}</span></a></li>`;
    }).join('\n')}</ul></section>`;
}
