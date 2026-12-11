import { describe, it, expect } from 'vitest';
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

// The home page and /about say what the map does that Google My Maps (5 MB, 2,000 rows) can't:
// every layer in full (owner, 2026-12-11). The counts come from the catalog at build time.
const page = (name: string) => resolve(__dirname, '..', name);
const catalog = JSON.parse(readFileSync(resolve(__dirname, '../../catalog.json'), 'utf8'));
const rows = (id: string) => (catalog.layers.find((l: { id: string }) => l.id === id) as { rows: number }).rows;
const fmt = (n: number) => n.toLocaleString('en-IN');

describe.runIf(existsSync(page('index.html')) && existsSync(page('about.html')))('every layer in full, on the home page and /about', () => {
  for (const name of ['index.html', 'about.html']) {
    it(name, () => {
      const html = readFileSync(page(name), 'utf8');
      expect(html).not.toContain('<!-- FULL_LAYERS -->');
      expect(html).toContain('Every layer opens in full, however big');
      expect(html).toContain(`<a href="/view/gs_wildlife">${fmt(rows('gs_wildlife'))} wildlife areas</a>`);
      expect(html).toContain(`<a href="/view/nhp_hospitals">${fmt(rows('nhp_hospitals'))} hospitals</a>`);
      expect(html).toContain('Take a filtered part to Google My Maps, QGIS or a spreadsheet.');
    });
  }
});
