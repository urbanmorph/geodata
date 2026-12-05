// Breadcrumbs: the trail under the header and its BreadcrumbList JSON-LD, from one
// list, so what people see and what search engines read always match. A trail is
// [name, path] pairs below Home, the current page last. Used by the prerendered
// pages (web/scripts/seo-head.mjs crumbs, shared-chrome.mjs renderNav), the layer
// pages (/view/<id>, and the map bar) and the community layer pages (/c/<id>).
import { escapeHtml as esc } from './format.mjs';
import { SITE_ORIGIN } from './brand.mjs';

const HOME = ['Home', '/'];

/** BreadcrumbList for a trail, Home first, absolute item URLs. */
export function breadcrumbList(trail) {
  return {
    '@type': 'BreadcrumbList',
    itemListElement: [HOME, ...trail].map(([name, path], i) => ({ '@type': 'ListItem', position: i + 1, name, item: SITE_ORIGIN + path })),
  };
}

/** The trail a page's JSON-LD declares (its BreadcrumbList, at the top or in @graph); [] when none. */
export function trailOf(structuredData) {
  const list = [structuredData, ...(structuredData?.['@graph'] || [])].find((d) => d?.['@type'] === 'BreadcrumbList');
  return (list?.itemListElement || []).slice(1).map(({ name, item }) => [name, item.slice(SITE_ORIGIN.length)]);
}

/** The visible trail: Home and each step linked, the current page last and unlinked. '' for no trail (the home page). */
export function breadcrumbsHtml(trail, { className = 'crumbs' } = {}) {
  if (!trail.length) return '';
  const items = [HOME, ...trail].map(([name, path], i, all) =>
    i === all.length - 1 ? `<li><span aria-current="page">${esc(name)}</span></li>` : `<li><a href="${esc(path)}">${esc(name)}</a></li>`);
  return `<nav class="${className}" aria-label="Breadcrumb"><ol>${items.join('')}</ol></nav>`;
}

/** A curated layer's trail: All layers, its theme (when the theme has a name), the layer.
 *  `categories` is the catalogue's theme id to name map; /layers#<theme> is the theme's section. */
export function layerTrail({ id, category }, title, categories = {}) {
  const theme = category && categories[category];
  return [['All layers', '/layers'], ...(theme ? [[theme, `/layers#${category}`]] : []), [title, `/view/${id}`]];
}
