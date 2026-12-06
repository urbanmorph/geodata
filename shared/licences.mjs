// Licence id -> terms URL, for every surface (prerender JSON-LD, /view and /c
// pages, the map's About panel, the submit allow-list). Exact ids only: a
// substring match once sent "CC-BY-NC-4.0" to plain CC BY 4.0.
import { escapeHtml } from './format.mjs';

export const LICENCE_URLS = Object.freeze({
  'CC0-1.0': 'https://creativecommons.org/publicdomain/zero/1.0/',
  'CC-BY-4.0': 'https://creativecommons.org/licenses/by/4.0/',
  'CC-BY-SA-4.0': 'https://creativecommons.org/licenses/by-sa/4.0/',
  'CC-BY-2.5-IN': 'https://creativecommons.org/licenses/by/2.5/in/',
  'CC-BY-SA-2.5-IN': 'https://creativecommons.org/licenses/by-sa/2.5/in/',
  'CC-BY-NC-4.0': 'https://creativecommons.org/licenses/by-nc/4.0/',
  'CC-BY-NC-SA-4.0': 'https://creativecommons.org/licenses/by-nc-sa/4.0/',
  'ODbL-1.0': 'https://opendatacommons.org/licenses/odbl/1-0/',
  'ODC-PDDL-1.0': 'https://opendatacommons.org/licenses/pddl/1-0/',
  'GODL-India': 'https://data.gov.in/government-open-data-license-india',
  'CDLA-Permissive-2.0': 'https://cdla.dev/permissive-2-0/',
  'Apache-2.0': 'https://www.apache.org/licenses/LICENSE-2.0',
  MIT: 'https://opensource.org/licenses/MIT',
  Unlicense: 'https://unlicense.org/',
  // Publisher terms that are not a licence id (with the layer's non_commercial flag when they say so).
  'NRSC terms': 'https://www.nrsc.gov.in/nrscnew/termsConditions.php',
  // No open licence: the 2013 policy lets anyone use downloaded India-WRIS data and asks for credit.
  'India-WRIS terms': 'https://cwc.gov.in/sites/default/files/hddp2013.pdf',
  // LGD's copyright policy: reproduce free in any format for any use, accurately, not misleadingly, with credit.
  'LGD terms': 'https://lgdirectory.gov.in/copyRightPolicy.do',
});

/** Terms URL for a licence id; a dual licence ("CC0-1.0 / CC-BY-4.0") uses the first. */
export function licenceUrl(id) {
  if (!id) return undefined;
  return LICENCE_URLS[String(id).split('/')[0].trim()];
}

/** Non-commercial licences must carry a visible "Non-commercial only" label. */
export function isNonCommercial(id) {
  return /(^|-)NC(-|$)/.test(String(id ?? ''));
}

export const NC_LABEL = 'Non-commercial only';
/** What every page says about the data (owner-approved, 2026-12-05): most layers are open, a few are NC. */
export const OPEN_DATA_NOTE = 'Open data, credited to its source. A few layers are for non-commercial use only and say so.';
/** What a program (API, MCP) is told about a non-commercial layer, in plain words. */
export const NC_NOTICE =
  "Non-commercial use only: this layer's licence does not allow commercial use. " +
  'Check its licence before using it in a product, for a client or in paid work.';

/** NC by its licence id, or by the catalog flag for terms that are not a licence id ("no commercial purposes"). */
export function layerIsNonCommercial(layer) {
  return layer?.non_commercial === true || isNonCommercial(layer?.licence);
}

/** The licence badge (linked when the id is known; a dual licence links each), then "Non-commercial only"
 *  when NC. One builder for every page. */
export function licenceBadgeHtml(licence, nonCommercial = isNonCommercial(licence)) {
  const nc = nonCommercial ? ' lic-badge--nc' : '';
  const ncLabel = nonCommercial ? ` <span class="badge lic-badge lic-badge--nc">${NC_LABEL}</span>` : '';
  const parts = String(licence).split('/').map((p) => p.trim()).filter(Boolean);
  if (parts.length > 1) {
    // A dual licence ("CC0-1.0 / CC-BY-4.0"): one badge, each licence its own link.
    const each = parts.map((p) => {
      const href = LICENCE_URLS[p];
      return href ? `<a href="${escapeHtml(href)}" target="_blank" rel="noopener">${escapeHtml(p)}</a>` : escapeHtml(p);
    });
    return `<span class="badge lic-badge lic-badge--multi${nc}">${each.join(' / ')}</span>${ncLabel}`;
  }
  const href = licenceUrl(licence);
  const link = href ? ` href="${escapeHtml(href)}" target="_blank" rel="noopener"` : '';
  return `<a class="badge lic-badge${nc}"${link}>${escapeHtml(licence)}</a>${ncLabel}`;
}
