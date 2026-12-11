// The dev server re-runs the prerender when one of its inputs changes: every
// page template, the build scripts, shared/ and catalog.json. Its own outputs
// (web/*.html, web/public/) must not trigger it, or it would loop.
import { describe, it, expect } from 'vitest';
import { readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { prerenderWatchPaths, triggersPrerender } from '../scripts/prerender-watch.mjs';

const WEB = resolve(__dirname, '..');
const at = (...p: string[]) => resolve(WEB, ...p);

describe('prerender dev watcher', () => {
  it('re-runs for every page template', () => {
    const templates = readdirSync(WEB).filter((f) => f.endsWith('.template.html'));
    expect(templates.length).toBeGreaterThan(10);
    for (const t of templates) expect(triggersPrerender(at(t), WEB), t).toBe(true);
  });
  it('re-runs for the build scripts, shared/ and catalog.json', () => {
    expect(triggersPrerender(at('scripts', 'prerender.mjs'), WEB)).toBe(true);
    expect(triggersPrerender(at('scripts', 'shared-chrome.mjs'), WEB)).toBe(true);
    expect(triggersPrerender(at('..', 'shared', 'search.mjs'), WEB)).toBe(true);
    expect(triggersPrerender(at('..', 'shared', 'keyring.ts'), WEB)).toBe(true);
    expect(triggersPrerender(at('..', 'catalog.json'), WEB)).toBe(true);
  });
  it('ignores its own outputs and unrelated files', () => {
    expect(triggersPrerender(at('index.html'), WEB)).toBe(false);
    expect(triggersPrerender(at('public', 'catalog.json'), WEB)).toBe(false);
    expect(triggersPrerender(at('public', 'sitemap.xml'), WEB)).toBe(false);
    expect(triggersPrerender(at('src', 'main.ts'), WEB)).toBe(false);
    expect(triggersPrerender(at('..', 'shared-other', 'x.mjs'), WEB)).toBe(false);
  });
  it('watches the folders outside the Vite root', () => {
    expect(prerenderWatchPaths(WEB)).toEqual(expect.arrayContaining([at('scripts'), at('..', 'shared'), at('..', 'catalog.json')]));
  });
});
