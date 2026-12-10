// A browser must not show a day-old page after a deploy (owner, 2026-12-10: /mcp looked old after #437).
// The deploy purges Cloudflare (scripts/purge-cache.mjs), so the edge may keep its long stale window
// (CDN-Cache-Control); the browser's own stale window stays short.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const headers = readFileSync(resolve(__dirname, '../public/_headers'), 'utf8');
const PAGES = ['/', '/index.html', '/layers', '/about', '/design', '/preview', '/docs', '/mcp', '/privacy', '/terms'];

function rules(path: string): Record<string, string> {
  const lines = headers.split('\n');
  const at = lines.findIndex((l) => l === path);
  expect(at, `${path} has a rule`).toBeGreaterThan(-1);
  const out: Record<string, string> = {};
  for (const l of lines.slice(at + 1)) {
    const m = /^\s+([A-Za-z-]+):\s*(.*)$/.exec(l);
    if (!m) break;
    out[m[1].toLowerCase()] = m[2];
  }
  return out;
}
const seconds = (v: string, key: string) => Number(new RegExp(`${key}=(\\d+)`).exec(v)?.[1] ?? 0);

describe('pages: a short browser stale window, a long one only at the purged edge', () => {
  it.each(PAGES)('%s', (path) => {
    const r = rules(path);
    expect(seconds(r['cache-control'], 'stale-while-revalidate')).toBeLessThanOrEqual(300);
    expect(seconds(r['cache-control'], 'max-age')).toBeLessThanOrEqual(300);
    expect(r['cdn-cache-control']).toMatch(/stale-while-revalidate=86400/);
  });
});
