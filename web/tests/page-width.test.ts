// Every page shares one column width, so the logo, nav and footer stay put
// when you move between pages. Reading pages keep a 720px line length inside it.
import { describe, it, expect } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
// @ts-expect-error: plain .mjs
import { TOKENS } from '../scripts/shared-chrome.mjs';
import { LAYOUT } from '../../shared/tokens.mjs';

const web = resolve(__dirname, '..');
const chrome = readFileSync(resolve(web, 'scripts/shared-chrome.mjs'), 'utf8');
const pages = [...readdirSync(web).filter((f) => f.endsWith('.template.html'))];

describe('one page width', () => {
  it('the shared styles set the column to 1120px', () => {
    expect(LAYOUT['--page-max']).toBe('1120px');
    expect(TOKENS).toContain('--page-max: 1120px;');
  });
  for (const f of pages) {
    it(`${f} does not set its own width`, () => {
      expect(readFileSync(resolve(web, f), 'utf8')).not.toMatch(/--page-max:/);
    });
  }
  it('reading text keeps its measure', () => {
    // The sheet itself spans the column (like /docs); only its text is held to --measure.
    expect(chrome).not.toMatch(/\.prose \{ max-width/);
    expect(chrome).toMatch(/\.prose :is\(p, ul, ol, dl\) \{ max-width: var\(--measure\); \}/);
    expect(chrome).toMatch(/\.page main :is\(p, ul, ol, dd\) \{ max-width: var\(--measure\); \}/);
  });
});

it('table cells wrap long paths, so tables fit a phone', () => {
  expect(chrome).toMatch(/\.page td \{[^}]*overflow-wrap: anywhere/);
});

it('on phones every page keeps 16px sides, the same as the header logo', () => {
  // 16px, or the notch's inset in landscape when that is wider (audit P9)
  expect(chrome).toContain('body.page { padding: 0 max(var(--sp-4), ${SAFE_X}) 60px; }');
  expect(readFileSync(resolve(web, 'index.template.html'), 'utf8')).toContain('body { padding: 0 max(var(--sp-4), max(env(safe-area-inset-left), env(safe-area-inset-right))) 60px; }');
});
