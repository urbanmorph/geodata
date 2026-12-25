// Fixes from the second web review (Nov 2026). Wiring without a seam of its own
// is pinned on the source, as review-websrc.test.ts does.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const src = (f: string) => readFileSync(resolve(__dirname, '..', f), 'utf8');
/** Source with // and /* comments removed, so only code and strings remain. */
const code = (f: string) => src(f).replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:'"`])\/\/.*$/gm, '$1');
/** The body of a top-level function in a source file. */
const fnBody = (file: string, name: string) => {
  const s = code(file);
  const start = s.search(new RegExp(`function ${name}\\(`));
  expect(start, `${name} in ${file}`).toBeGreaterThan(-1);
  return s.slice(start, s.indexOf('\n}\n', start));
};

describe('closing the map while it first loads', () => {
  it('a show that resumes after the map was closed opens nothing', () => {
    const show = fnBody('src/main.ts', 'showMap');
    expect(show).toMatch(/const show = \+\+shows;/);
    expect(show).toMatch(/await loadMap\(\);\s*if \(show !== shows\) return;/);
    // The yield before building the map (its own task, not one long one) is checked again too.
    expect(show).toMatch(/await new Promise\(\(r\) => setTimeout\(r\)\);\s*if \(show !== shows\) return;\s*await m\.openLayer/);
    expect(fnBody('src/main.ts', 'hideMap')).toMatch(/shows\+\+;/);
  });
});

describe('focus and names on the map surfaces', () => {
  it('opening the Filter panel moves focus into it (its heading), on first build and on reopen', () => {
    const m = code('src/map-filter-ui.ts');
    expect(m).toMatch(/const focusFilterPanel = \(\) => filterPanel\(\)\?\.querySelector<HTMLElement>\('\.filter-panel__title'\)\?\.focus\(\{ preventScroll: true \}\);/);
    expect((m.match(/focusFilterPanel\(\);/g) || []).length).toBe(2);
    expect(code('src/filter.ts')).toMatch(/<span class="filter-panel__title" tabindex="-1">Filter &amp; export<\/span>/);
  });

  it('the locate sheet dialog has a name', () => {
    expect(src('index.template.html')).toMatch(/<div class="locate-sheet" id="locate-sheet" role="dialog" aria-label="Location details"/);
  });

  it('the ward list arrives in its own slot, so the About panel keeps focus', () => {
    const m = code('src/map-toolbar.ts');
    expect(m).toMatch(/\[data-ward-slot\]/);
    expect(m).not.toMatch(/render\(idx\)/);
  });
});

describe('"Zoom to it" frames the feature once', () => {
  it('a new pick drops the previous idle handler instead of stacking them', () => {
    const m = code('src/map.ts');
    expect(m).toMatch(/if \(zoomFitOnIdle\) map\?\.off\('idle', zoomFitOnIdle\);/);
    // "Zoom to it", a searched place and "Whole map" each drop a fit still waiting, or it pulls the map back
    for (const f of ['function highlightAndZoom(', 'function readyForPlace(', 'clear: () => {']) {
      expect(m.slice(m.indexOf(f)).slice(0, 1200), f).toContain('cancelPendingFit()');
    }
    expect(m).not.toMatch(/map\.once\('idle', \(\) => \{\s*if \(!map\) return;\s*try \{\s*const feats/);
  });
});
