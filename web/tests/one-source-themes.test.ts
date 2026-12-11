// One list of themes (audit 2026-12-12, Tier 3): catalog.json `categories` is
// what /layers shows. shared/themes.json is the copy every other surface reads
// (the Contribute form, /api/submit, collect, realms.json), pinned to it here.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { THEMES, THEME_IDS, isTheme, themeLabel } from '../../shared/themes.mjs';
import { OPEN_LICENCES } from '../../shared/licences.mjs';
import { themeOptionsHtml, licenceOptionsHtml } from '../scripts/form-options.mjs';

const read = (p: string) => readFileSync(resolve(__dirname, p), 'utf8');
const catalog = JSON.parse(read('../../catalog.json')) as { categories: Record<string, string> };

describe('shared/themes', () => {
  it('is catalog.json categories: the same ids, labels and order', () => {
    expect(Object.fromEntries(THEMES)).toEqual(catalog.categories);
    expect(THEME_IDS).toEqual(Object.keys(catalog.categories));
  });

  it('realms.json gives every theme a default realm, and names no other', () => {
    const defaults = JSON.parse(read('../../shared/realms.json')).categories as Record<string, string>;
    expect(Object.keys(defaults)).toEqual(THEME_IDS);
  });

  it('knows a theme by its exact id, and labels an unknown one by its id', () => {
    expect(isTheme('economy')).toBe(true);
    expect(isTheme('administrative')).toBe(false);
    expect(isTheme('toString')).toBe(false);
    expect(themeLabel('health-edu')).toBe('Health & education');
    expect(themeLabel('administrative')).toBe('administrative');
  });
});

describe('the Contribute form takes its choices from the shared lists', () => {
  const template = read('../preview.template.html');

  it('the template has no hand-written theme or licence options', () => {
    expect(template).toMatch(/<select id="f-cat"[^>]*>\s*<!-- THEME_OPTIONS -->\s*<\/select>/);
    expect(template).toMatch(/<select id="f-lic"[^>]*>\s*<!-- LICENCE_OPTIONS -->\s*<\/select>/);
    expect(template).not.toContain('value="administrative"');
  });

  it('offers every theme, by its catalog label, after an empty "pick one"', () => {
    const html = themeOptionsHtml(THEMES);
    const values = [...html.matchAll(/<option value="([^"]*)">([^<]*)<\/option>/g)].map((m) => [m[1], m[2]]);
    expect(values[0]).toEqual(['', 'pick one']);
    expect(values.slice(1).map(([v]) => v)).toEqual(THEME_IDS);
    expect(html).toContain('<option value="people">People &amp; places</option>');
  });

  it('offers exactly the open licences the server accepts', () => {
    const html = licenceOptionsHtml(OPEN_LICENCES);
    const values = [...html.matchAll(/<option value="([^"]*)">/g)].map((m) => m[1]);
    expect(values).toEqual(['', ...OPEN_LICENCES.map((l) => l.id)]);
  });
});
