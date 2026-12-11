// What the dev server (vite.config.ts) watches to re-run prerender.mjs: every
// page template (*.template.html in the Vite root, which Vite already watches),
// the build scripts, shared/ and catalog.json. Its outputs (web/*.html,
// web/public/) are not inputs, so a regeneration never triggers another.
import { dirname, resolve, sep } from 'node:path';

/** Inputs outside what Vite watches on its own; add them to the dev watcher. */
export function prerenderWatchPaths(root) {
  return [resolve(root, 'scripts'), resolve(root, '..', 'shared'), resolve(root, '..', 'catalog.json')];
}

/** True when a change to `file` (absolute) should re-run the prerender. */
export function triggersPrerender(file, root) {
  const f = resolve(file);
  const [scripts, shared, catalog] = prerenderWatchPaths(root);
  if (f === catalog) return true;
  if (dirname(f) === resolve(root)) return f.endsWith('.template.html');
  return f.startsWith(scripts + sep) || f.startsWith(shared + sep);
}
