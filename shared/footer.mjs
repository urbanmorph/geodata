// The site footer, one definition for every surface: the prerendered pages
// (via web/scripts/shared-chrome.mjs), the community layer pages (/c/<id>)
// and collect's home (its links line, absolute). Add a link here once.
//
// The header nav keeps the five main places; the footer carries every page, in
// groups, so in the installed app (no browser back button or address bar) any
// page is reachable from any page (tests/site-navigation.test.ts checks each
// link and #anchor exists).
import { escapeHtml as esc } from './format.mjs';
import { SITE_ORIGIN } from './brand.mjs';
import { OPEN_DATA_NOTE } from './licences.mjs';

// [label, href]; a leading "/" is a bharatlas.com page.
export const FOOTER_GROUPS = [
  {
    title: 'Explore',
    links: [
      ['Home', '/'],
      ['All layers', '/layers'],
      ['Find my ward', '/#find-my-ward'],
      ['Releases', '/releases'],
      ['Collect', 'https://collect.bharatlas.com'],
    ],
  },
  {
    title: 'Build',
    links: [
      ['API docs', '/docs'],
      ['API reference', '/docs#reference'],
      ['MCP server', '/mcp'],
      ['Licences', '/docs#licences'],
    ],
  },
  {
    title: 'Take part',
    links: [
      ['Add a map', '/preview'],
      ['Request a layer', '/take-part#request'],
      ['Support layers', '/take-part#support'],
      ['Grants', '/take-part#grants'],
      ['Challenge', '/challenge'],
    ],
  },
  {
    title: 'About',
    links: [
      ['About', '/about'],
      ['Privacy', '/privacy'],
      ['Terms', '/terms'],
      ['Design', '/design'],
      ['Status', 'https://status.bharatlas.com/'],
      ['Code on GitHub', 'https://github.com/urbanmorph/geodata'],
    ],
  },
];

const ABOUT = FOOTER_GROUPS.at(-1).links;
const CREDIT = 'made by <a href="https://urbanmorph.com">urbanmorph</a> · a digital commons · <a href="https://pdgi.org">pdgi.org</a>';
const DEFAULT_NOTE = OPEN_DATA_NOTE;

const link = ([label, href], absolute = false) =>
  `<a href="${absolute && href.startsWith('/') ? SITE_ORIGIN + href : href}">${esc(label)}</a>`;

/** One line: the About group's links and the credit. For collect's home, on another host (`absolute`). */
export function footerLinksHtml({ absolute = false } = {}) {
  return `${ABOUT.map((l) => link(l, absolute)).join(' · ')} · ${CREDIT}`;
}

/** The whole footer: every page in its group, a note (page-specific, or the default), the credit. */
export function footerHtml({ note = DEFAULT_NOTE } = {}) {
  const groups = FOOTER_GROUPS.map(({ title, links }) =>
    `<div class="site-footer__group"><h2 class="site-footer__h">${esc(title)}</h2><ul>${links.map((l) => `<li>${link(l)}</li>`).join('')}</ul></div>`);
  return `<footer class="site-footer"><nav class="site-footer__nav" aria-label="Site">${groups.join('')}</nav>` +
    `<p>${esc(note)}</p><p>${CREDIT}</p></footer>`;
}
