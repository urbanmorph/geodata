// /challenge: what people can do with bharatlas, and CoRE Stack as the next step (owner, 2026-12-29). It has no forms:
// maps go through Take part, and entries through CoRE Stack's page, which holds the ideas, set-up steps and rules.
import { describe, it, expect } from 'vitest';
import { readFileSync, statSync } from 'node:fs';
import { resolve } from 'node:path';
import { onRequestPost } from '../functions/api/challenge';
import { STATIC_PAGES as SITEMAP } from '../../shared/sitemap.mjs';
import { layerIsNonCommercial } from '../../shared/licences.mjs';
// @ts-expect-error: plain .mjs
import { QUESTIONS, questionList, VIDEO, videoHtml, CORE_PAGE } from '../scripts/challenge-page.mjs';

const web = resolve(__dirname, '..');
const read = (f: string) => readFileSync(resolve(web, f), 'utf8');
const html = read('challenge.html');
const visible = html.replace(/<(style|script)[\s\S]*?<\/\1>/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const layers: { id: string }[] = JSON.parse(read('../catalog.json')).layers;

describe('the challenge page', () => {
  it('is built, in the site\'s own words', () => {
    expect(html).not.toMatch(/<!-- [A-Z_]+ -->/);
    expect(visible).not.toMatch(/undefined|Bharatlas|This page is a draft|prize/);
    expect(visible).not.toContain('—');
    expect(visible).toContain('There is no last date.');
  });
  it('sends people to request a map or add one, and keeps no form of its own but the search', () => {
    expect(html).toMatch(/href="\/take-part\?from=challenge#request"/);
    expect(html).toMatch(/href="\/preview\?from=challenge"/);
    expect(html.match(/<form\b[^>]*>/g)).toEqual([expect.stringMatching(/action="\/"/)]);
    expect(html).not.toMatch(/<textarea|turnstile/i);
  });
  it('keeps the addresses CoRE Stack\'s page links to', () => {
    for (const id of ['home', 'send', 'share']) expect(html, id).toMatch(new RegExp(`\\bid="${id}"`));
  });
  it('has a part for every link inside it', () => {
    const ids = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]));
    expect([...html.matchAll(/href="#([^"]*)"/g)].map((m) => m[1]).filter((h) => !ids.has(h))).toEqual([]);
  });
  it('leaves ideas, set-up, examples, rules and entries to CoRE Stack\'s page', () => {
    for (const part of ['csos', 'researchers', 'starter-kit', 'mock-ups', 'submissions']) expect(html, part).toContain(`href="${CORE_PAGE}#${part}"`);
    expect(html).toMatch(/href="https:\/\/docs\.google\.com\/forms\//);
  });
  it('is one short page', () => expect(visible.split(' ').length).toBeLessThan(560));
});

describe('the questions to start with', () => {
  it('each open a layer we have, free for any use', () => {
    const byId = new Map(layers.map((l) => [l.id, l]));
    expect(QUESTIONS).toHaveLength(6);
    for (const id of QUESTIONS.flatMap((q: { layers: string[] }) => q.layers)) {
      expect(byId.has(id), id).toBe(true);
      expect(layerIsNonCommercial(byId.get(id)), id).toBe(false);
    }
    for (const { layers: [first], pic } of QUESTIONS) {
      expect(html).toContain(`href="/view/${first}"`);
      expect(html, pic).toMatch(new RegExp(`/challenge-media/${pic}\\.[^>]*alt="Map: [^"]+\\. [^"]+\\."`));
      const src = html.match(new RegExp(`/challenge-media/${pic}\\.[0-9a-f]{8}\\.webp`))?.[0] ?? '';
      expect(statSync(resolve(web, 'public', src.slice(1))).size, pic).toBeLessThan(100_000);
    }
  });
  it('stop the build when a layer is gone', () => {
    expect(() => questionList([{ q: 'Q', pic: 'tanks', layers: ['gone'] }], { layers: [] })).toThrow(/gone/);
    expect(() => questionList([{ q: 'Q', pic: 'nope', layers: [] }], { layers: [] })).toThrow(/nope/);
  });
});

describe('the video', () => {
  const v = { title: 'How to use bharatlas', text: 'T', length: 'Three minutes', wide: 'https://data.bharatlas.com/w.mp4', upright: 'https://data.bharatlas.com/u.mp4', cover: '/challenge-media/w.webp', coverUpright: '/challenge-media/u.webp', captions: '/challenge-media/c.vtt' };
  it('has its place near the top, and shows nothing when there is none', () => {
    expect(read('challenge.template.html')).toMatch(/id="home"[\s\S]*page-title[\s\S]*<!-- CH_VIDEO -->[\s\S]*id="try"/);
    expect(videoHtml(null)).toBe('');
  });
  it('loads nothing until it is played, with captions, and an upright one for phones', () => {
    const h = videoHtml(v);
    expect(h).toMatch(/<video controls[^>]*playsinline[^>]*preload="none"/);
    expect(h).not.toMatch(/autoplay/);
    expect(h).toMatch(/<source media="\(max-width: 640px\)" src="https:\/\/data\.bharatlas\.com\/u\.mp4"/);
    expect(h).toMatch(/<track kind="captions" srclang="en"/);
  });
  it('is on the page, with every file we keep here in place and its version in its name', () => {
    expect(html).toContain('<h2>How to use bharatlas</h2>');
    for (const k of ['wide', 'upright']) expect(VIDEO[k]).toMatch(/^https:\/\/data\.bharatlas\.com\/site\/challenge\/[\w-]+\.[0-9a-f]{8}\.mp4$/);
    for (const k of ['cover', 'coverUpright', 'captions']) {
      expect(VIDEO[k]).toMatch(/^\/challenge-media\/[\w-]+\.[0-9a-f]{8}\.(webp|vtt)$/);
      expect(statSync(resolve(web, 'public', VIDEO[k].slice(1))).size, k).toBeGreaterThan(0);
    }
  });
  it('may play from our own file store', () => {
    expect(read('public/_headers')).toMatch(/Content-Security-Policy:[^\n]*; media-src 'self' https:\/\/data\.bharatlas\.com;/);
  });
});

describe('the old forms', () => {
  it('a page kept open from before says where to go, and nothing is kept', async () => {
    const res = await onRequestPost({} as never);
    expect(res.status).toBe(410);
    expect(((await res.json()) as { error: string }).error).toMatch(/closed[\s\S]*bharatlas\.com\/take-part/);
  });
  it('the privacy page no longer says we collect them', () => {
    const p = read('privacy.html');
    expect(p).not.toMatch(/<span class="k">Challenge forms/);
    expect(p).not.toMatch(/except the CoRE Stack team/);
  });
});

describe('finding the page', () => {
  it('search engines may list it, and Take part links to it', () => {
    expect(html).not.toMatch(/noindex/);
    const block = read('public/_headers').split(/\n(?=\/)/).find((b) => b.startsWith('/challenge\n'));
    expect(block).toMatch(/CDN-Cache-Control/);
    expect(block).not.toMatch(/noindex/);
    expect(SITEMAP.some((p: { loc: string }) => p.loc.endsWith('/challenge'))).toBe(true);
    expect(read('take-part.html')).toMatch(/href="\/challenge"/);
  });
  it('the front page has one card for it above the map, with both logos', () => {
    const home = read('index.html');
    expect(home.match(/href="\/challenge"/g)).toHaveLength(2);   // the card and the footer
    expect(home).toMatch(/<a class="teaser" href="\/challenge">[\s\S]*?corestack-logo\.webp[\s\S]*?favicon\.svg[\s\S]*?CoRE Stack and bharatlas challenge/);
    expect(home).toMatch(/<a class="teaser" href="\/challenge">[\s\S]*?<\/a>\s*<figure class="india-map"/);
  });
  it('shows CoRE Stack\'s logo with its name', () => {
    expect(html).toMatch(/<img src="\/corestack-logo\.webp" alt="CoRE Stack"/);
    expect(statSync(resolve(web, 'public/corestack-logo.webp')).size).toBeGreaterThan(0);
  });
});
