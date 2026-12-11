// Option lists for the create + edit forms (id, label), and the server's check
// of them (validate-collection.ts).
import { OPEN_LICENCES as ALLOWED } from '../../shared/licences.mjs';
import { THEMES, themeLabel } from '../../shared/themes.mjs';

// The bharatlas themes a published map slots into (shared/themes.json, the same
// list as /layers), with 'other' first: the default.
export const CATEGORIES: [string, string][] = [...THEMES]
  .sort(([a], [b]) => Number(b === 'other') - Number(a === 'other'))
  .map(([id, label]) => [id, label]);

export const CATEGORY_IDS: readonly string[] = CATEGORIES.map(([id]) => id);
/** A theme's name (layer picker groups); its id when it isn't a theme. */
export const categoryLabel = (id: string): string => themeLabel(id);

// Licences: the allow-list community submissions use (shared/licences.mjs),
// with collect's shorter names, CC0 first: the default for a new map (owner, 2026-11-20). The form
// says so beside the choice, so nobody publishes under it without being told.
const SHORT: Record<string, string> = {
  'CC-BY-4.0': 'CC BY 4.0 (credit required)',
  'CC0-1.0': 'CC0 (public domain)',
  'CC-BY-SA-4.0': 'CC BY-SA 4.0',
  'ODbL-1.0': 'ODbL 1.0',
  'ODC-PDDL-1.0': 'PDDL 1.0',
  'GODL-India': 'GODL India',
  'CDLA-Permissive-2.0': 'CDLA Permissive 2.0',
};
export const DEFAULT_LICENCE = 'CC0-1.0';
export const OPEN_LICENCES: [string, string][] = ALLOWED
  .map((l): [string, string] => [l.id, SHORT[l.id] ?? l.name])
  .sort((a, b) => Number(b[0] === DEFAULT_LICENCE) - Number(a[0] === DEFAULT_LICENCE));
