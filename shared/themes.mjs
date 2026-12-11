// The themes (a layer's `category` in code, the API and the MCP), in display
// order. catalog.json `categories` is what /layers shows; themes.json is its
// copy for every surface that has no catalog at hand (the Contribute form,
// /api/submit, collect, realms.json, scripts/build_catalog.py), and
// web/tests/one-source-themes.test.ts keeps the two equal.
import DATA from './themes.json' with { type: 'json' };

/** [id, label] in display order. */
export const THEMES = Object.freeze(Object.entries(DATA));

/** The theme ids, in display order. */
export const THEME_IDS = Object.freeze(THEMES.map(([id]) => id));

/** Whether `id` is a theme (exact id). */
export const isTheme = (id) => typeof id === 'string' && Object.hasOwn(DATA, id);

/** A theme's label; an unknown id (an old submission's) is shown as itself. */
export const themeLabel = (id) => (isTheme(id) ? DATA[id] : id);
