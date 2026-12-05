import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { FOOTER } from '../scripts/shared-chrome.mjs';
import { OPEN_DATA_NOTE } from '../../shared/licences.mjs';
import { ROBOTS } from '../functions/robots.txt';
import { renderOgSvg } from '../functions/lib/og-template';

// Owner-approved (mobile audit P12, 2026-12-05): a few layers are non-commercial (NRSC terms), so no
// surface may say every layer is openly licensed. One sentence says it everywhere the claim was.
const NOTE = 'Open data, credited to its source. A few layers are for non-commercial use only and say so.';
const root = resolve(__dirname, '../..');
const read = (p: string) => readFileSync(resolve(root, p), 'utf8');
// Comment-wrapped text (robots.txt) and HTML read as one line of words.
const flat = (s: string) => s.replace(/\n#\s*/g, ' ').replace(/\s+/g, ' ').replace(/’/g, "'");

describe('the open data sentence', () => {
  it('is the one shared constant', () => {
    expect(OPEN_DATA_NOTE).toBe(NOTE);
  });

  it('is the footer note on every page', () => {
    expect(FOOTER).toContain(NOTE);
    expect(FOOTER).not.toMatch(/Open licences only/i);
  });

  it.each([
    'web/docs.template.html',
    'web/mcp.template.html',
    'web/public/llms.txt',
    'README.md',
    'mcp/README.md',
    'web/public/robots.txt',
    'web/public/manifest.webmanifest',
  ])('replaces the blanket claim in %s', (file) => {
    const text = flat(read(file));
    expect(text).toContain(NOTE);
    expect(text).not.toMatch(/Every layer keeps its source's open licence|All data is read-only and openly licensed|Open-licensed layers|open-licensed layers|each layer carries its own open licen[cs]e|keeps its own open licence|under open licences\./i);
  });

  it('robots.txt served by the function says it too', () => {
    expect(flat(ROBOTS)).toContain(NOTE);
  });

  it('the MCP server tells the assistant layers carry their own licence, not that all are open', () => {
    const tools = read('mcp/read-tools.js');
    expect(tools).not.toMatch(/carries its own source and open licence/);
  });

  it('the social card footer no longer says open licences', () => {
    expect(renderOgSvg({ title: 'X' })).not.toMatch(/open licences/);
  });
});
