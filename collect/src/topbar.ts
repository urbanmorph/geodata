// collect's header: its name, then the bharatlas mark linking to the atlas,
// and under it the atlas's main places, so collect never strands anyone
// outside bharatlas (same window, like the atlas's own links). One definition
// for the landing, the link-problem page and the 404.
import { wordmarkHtml, SITE_ORIGIN } from '../../shared/brand.mjs';

const ATLAS_LINKS: Array<[string, string]> = [
  ['All layers', '/layers'],
  ['Add a map', '/preview'],
  ['Take part', '/take-part'],
];

export function collectTopbarHtml(): string {
  const links = ATLAS_LINKS.map(([label, path]) => `<a href="${SITE_ORIGIN}${path}">${label}</a>`).join('');
  return `<div class="topbar"><span class="collect-name">collect</span>${wordmarkHtml({ href: `${SITE_ORIGIN}/`, className: 'brand', size: 18 })}</div>` +
    `<nav class="atlas-nav" aria-label="bharatlas">${links}</nav>`;
}
