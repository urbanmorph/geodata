// /take-part: one page for every way to take part (owner, 2026-12-05). Four cards: "Add a map" opens the file
// picker at once and hands the file to /preview (the home page's own hand-off, shared, not copied); the other three
// switch the form below in place, with the URL hash (#request, #support, #grants) naming the choice. The form and
// its endpoint moved here from /docs unchanged; /docs#request and friends land on the right card.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { kindCopy, kindFromLocation, hashFor, requiredFields } from '../src/request-layer';
import { takePartUrl } from '../src/docs-redirect';
import { FOOTER_GROUPS } from '../../shared/footer.mjs';
import { requestLayerUrl, supportLinkHtml, REQUEST_URL, SUPPORT_URL } from '../../shared/requested-by.mjs';
import { STATIC_PAGES, SITE_ORIGIN } from '../../shared/sitemap.mjs';
import { STATIC_PAGES as ROUTES } from '../functions/lib/routes';
// @ts-expect-error: plain .mjs
import { purgeUrls } from '../scripts/purge-cache.mjs';

const web = resolve(__dirname, '..');
const read = (f: string) => readFileSync(resolve(web, f), 'utf8');

describe('choosing a card', () => {
  it('the hash names the card: #request, #support, #grants; Request when none', () => {
    expect(kindFromLocation('', '#request')).toBe('new');
    expect(kindFromLocation('', '#support')).toBe('support');
    expect(kindFromLocation('', '#grants')).toBe('grant');
    expect(kindFromLocation('', '')).toBe('new');
    expect(kindFromLocation('', '#reference')).toBe('new');
    expect(kindFromLocation('?q=bus%20depots', '#request')).toBe('new');
  });

  it('a "Support this layer" link (?support=<id>) opens Support, whatever the hash', () => {
    expect(kindFromLocation('?support=lgd_states', '#support')).toBe('support');
    expect(kindFromLocation('?support=lgd_states', '')).toBe('support');
    expect(kindFromLocation('?support=bad%20id', '')).toBe('new');
  });

  it('each card writes its own hash, so the link can be shared', () => {
    expect(hashFor('new')).toBe('#request');
    expect(hashFor('support')).toBe('#support');
    expect(hashFor('grant')).toBe('#grants');
    for (const k of ['new', 'support', 'grant'] as const) expect(kindFromLocation('', hashFor(k))).toBe(k);
  });
});

describe('the form says what it is for', () => {
  it('Request: the "Requested by" credit, and Send request', () => {
    expect(kindCopy('new')).toEqual({
      nameLabel: 'Credit on the layer',
      nameHint: 'Your name, organisation or a handle, as it should appear once the layer is published. Type anonymous if you’d rather not be named.',
      emailHint: 'For our reply. Never shown, and deleted 12 months after you send this.',
      send: 'Send request',
    });
  });
  it('Support: the "Supported by" credit, and the UPI details by email', () => {
    expect(kindCopy('support')).toEqual({
      nameLabel: 'Credit on the layers',
      nameHint: 'Your name, organisation or a handle, shown on each layer you pick for a year. Type anonymous if you’d rather not be named.',
      emailHint: 'We’ll reply with the UPI details. Never shown, and deleted after 12 months.',
      send: 'Send',
    });
  });
  it('Grant: the organisation, no hint', () => {
    expect(kindCopy('grant')).toEqual({
      nameLabel: 'Organisation',
      nameHint: '',
      emailHint: 'For our reply. Never shown, and deleted after 12 months.',
      send: 'Send',
    });
  });
  it('no em-dash in any of it', () => {
    for (const k of ['new', 'support', 'grant'] as const) expect(JSON.stringify(kindCopy(k))).not.toContain('—');
  });
});

describe('the form shows which fields are required', () => {
  it('as the server requires them: a credit and an email always, plus what or what to fund', () => {
    expect(requiredFields('new')).toEqual(['what', 'name', 'email']);
    expect(requiredFields('support')).toEqual(['name', 'email']);
    expect(requiredFields('grant')).toEqual(['fund', 'name', 'email']);
  });
  it('each of those fields has a visible "required" mark in its label, hidden from screen readers (the field says it)', () => {
    const t = readFileSync(resolve(__dirname, '../take-part.template.html'), 'utf8');
    for (const id of ['what', 'fund', 'name', 'email']) {
      expect(t).toMatch(new RegExp(`<label for="rq-${id}"[^>]*>[\\s\\S]*?<span class="req-need" id="rq-${id}-need" aria-hidden="true">required</span>`));
    }
    for (const id of ['place', 'source']) expect(t).not.toContain(`id="rq-${id}-need"`);
  });
});

describe('/docs sends the form links on to /take-part', () => {
  it('#request, #support and #grants go to the same card, keeping ?q= and ?support=', () => {
    expect(takePartUrl('', '#request')).toBe('/take-part#request');
    expect(takePartUrl('', '#support')).toBe('/take-part#support');
    expect(takePartUrl('', '#grants')).toBe('/take-part#grants');
    expect(takePartUrl('?q=bus%20depots', '#request')).toBe('/take-part?q=bus%20depots#request');
    expect(takePartUrl('?support=lgd_states', '#support')).toBe('/take-part?support=lgd_states#support');
  });
  it('any other /docs link stays on /docs', () => {
    expect(takePartUrl('', '')).toBeNull();
    expect(takePartUrl('', '#reference')).toBeNull();
    expect(takePartUrl('?q=x', '#licences')).toBeNull();
  });
  it('/docs loads the redirect and keeps one short paragraph pointing at /take-part', () => {
    const docs = read('docs.template.html');
    expect(docs).toContain('<script type="module" src="/src/docs-redirect.ts"></script>');
    expect(docs).not.toContain('id="request-form"');
    expect(docs).not.toContain('/src/request-layer.ts');
    for (const id of ['request', 'support', 'grants']) expect(docs).not.toContain(`id="${id}"`);
    expect(docs).toContain('href="/take-part"');
  });
});

describe('every way in points at /take-part, or straight at the upload', () => {
  it('the footer: Add a map to /preview, the rest to their card', () => {
    const links = Object.fromEntries(FOOTER_GROUPS.find((g) => g.title === 'Take part')!.links);
    expect(links).toEqual({
      'Add a map': '/preview',
      'Request a layer': '/take-part#request',
      'Support layers': '/take-part#support',
      'Grants': '/take-part#grants',
      'Challenge': '/challenge',
    });
  });
  it('an empty search: Request this layer opens the request card with the search filled in', () => {
    expect(REQUEST_URL).toBe('/take-part#request');
    expect(SUPPORT_URL).toBe('/take-part#support');
    expect(requestLayerUrl('bus depots')).toBe('/take-part?q=bus%20depots#request');
    expect(requestLayerUrl('')).toBe('/take-part#request');
  });
  it("a map's About panel: Support this layer opens Support with the layer ticked", () => {
    expect(supportLinkHtml({ id: 'lgd_states', licence: 'CC0-1.0' })).toContain('href="/take-part?support=lgd_states#support"');
  });
  it('the home page and the privacy page', () => {
    expect(read('index.template.html')).toContain('<a href="/take-part#request">Request one</a>');
    expect(read('privacy.template.html')).toContain('<a href="/take-part">Take part</a>');
  });
});

describe('the page', () => {
  const t = read('take-part.template.html');

  it('is in the sitemap, the routes and the deploy purge', () => {
    expect(STATIC_PAGES.map((p) => p.loc)).toContain(`${SITE_ORIGIN}/take-part`);
    expect(ROUTES.has('take-part')).toBe(true);
    expect(purgeUrls({ layers: [] }, 'https://x')).toContain('https://x/take-part');
  });

  it('heads with the title and lede, in the page type scale', () => {
    expect(t).toContain('<h1 class="page-title">Take part in India’s open atlas</h1>');
    expect(t).toContain('Everything on bharatlas is open to everyone. Add a map you have, ask for one you need, or support the layers you rely on.');
  });

  it('has four cards: Add a map is a link to /preview with a file picker; the rest are pressed buttons', () => {
    expect(t).toMatch(/<a class="tp-card" id="tp-add" href="\/preview"/);
    expect(t).toMatch(/<input type="file" id="tp-file"[^>]* hidden/);
    for (const k of ['new', 'support', 'grant']) expect(t).toMatch(new RegExp(`<button class="tp-card" type="button" data-kind="${k}" aria-pressed="(true|false)"`));
    for (const label of ['Add a map', 'Request a layer', 'Support layers', 'Grants and partnerships']) expect(t).toContain(`<span class="tp-card__title">${label}</span>`);
    expect(t).toContain('<a href="/preview">or open the upload page</a>');
  });

  it('keeps the form as it was: the same id, fields, captcha and endpoint script', () => {
    expect(t).toContain('id="request-form"');
    for (const n of ['what', 'place', 'source', 'fund', 'name', 'email']) expect(t).toContain(`name="${n}"`);
    expect(t).toContain('data-sitekey="<!-- TURNSTILE_SITEKEY -->"');
    expect(t).toContain('<script type="module" src="/src/take-part.ts"></script>');
  });

  it('has an anchor for each card the footer links', () => {
    for (const id of ['request', 'support', 'grants']) expect(t).toContain(`id="${id}"`);
  });
});

describe('the file hand-off is shared with the home page, not copied', () => {
  const shared = read('src/file-handoff.ts');
  it('one module holds handOffFile and the drop-anywhere block, with its breadcrumbs', () => {
    expect(shared).toMatch(/export async function handOffFile/);
    expect(shared).toMatch(/export function wireDropAnywhere/);
    expect(shared).toContain('drop fired');
    expect(shared).toContain('stashed · sessionStorage:');
  });
  it('the home page and /take-part both import it', () => {
    const main = read('src/main.ts');
    expect(main).toContain("from './file-handoff'");
    expect(main).not.toMatch(/async function handOffFile/);
    expect(main).not.toContain("addEventListener('drop'");
    expect(read('src/take-part.ts')).toContain("from './file-handoff'");
  });
});

describe('panel layout on wide screens', () => {
  // Owner, 2026-12-05: Grants' short explanation left a tall empty column beside the form. The licence note now
  // sits in that column, under the explanation; on phones it drops below the form.
  it('the licence note is in the panel, placed beside the form, and follows the form on phones', () => {
    const html = read('take-part.template.html');
    const panel = html.slice(html.indexOf('id="tp-panel"'), html.indexOf('</main>'));
    expect(panel).toMatch(/class="note tp-lic"/);
    expect(html).toMatch(/grid-template-areas:\s*"box form"\s*"lic form"/);
    expect(html).toMatch(/max-width: 860px\)[^}]*grid-template-areas:\s*"box"\s*"form"\s*"lic"/);
  });
});
