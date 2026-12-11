// The Contribute form's <select> choices, built from the shared lists so the
// form offers exactly what /api/submit accepts (shared/themes.mjs,
// shared/licences.mjs OPEN_LICENCES).
import { escapeHtml as esc } from '../../shared/format.mjs';

const options = (pairs) => ['<option value="">pick one</option>',
  ...pairs.map(([v, label]) => `<option value="${esc(v)}">${esc(label)}</option>`)].join('\n              ');

/** The theme choices: [id, label] pairs in display order. */
export const themeOptionsHtml = (themes) => options(themes);

/** The licence choices: the open licences, by name. */
export const licenceOptionsHtml = (licences) => options(licences.map((l) => [l.id, l.name]));
