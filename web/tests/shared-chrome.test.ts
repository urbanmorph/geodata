import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
// @ts-expect-error — .mjs import resolves at test time, no type defs
import { TOKENS, FOOTER, NAV_LINKS, renderNav } from '../scripts/shared-chrome.mjs';

describe('TOKENS', () => {
  it('defines the published type scale', () => {
    expect(TOKENS).toContain('--fs-xs: 12px');
    expect(TOKENS).toContain('--fs-base: 15px');
    expect(TOKENS).toContain('--fs-display: 72px');
  });

  it('takes its colours from the brand module (navy links, saffron buttons)', () => {
    // Contrast is proven in contrast.test.ts and brand.test.ts.
    expect(TOKENS).toContain('--accent: #1A2A6C');
    expect(TOKENS).toContain('--accent-fill: #F28C28');
    expect(TOKENS).toContain('--accent: #F5A04A'); // dark-mode variant
  });

  it('declares dark-mode surface tokens that match mdshare bg/fg', () => {
    expect(TOKENS).toContain('--bg: #0a0a0a');
    expect(TOKENS).toContain('--fg: #ededed');
  });

  it('emits a keyboard-only focus ring (WCAG 2.4.7)', () => {
    expect(TOKENS).toMatch(/:focus-visible[\s\S]*outline:.*var\(--border-focus\)/);
    expect(TOKENS).toContain('--border-focus: 2px solid var(--accent-strong)');
  });

  it('draws the header as a full-width bar aligned to the page column (--page-max)', () => {
    expect(TOKENS).toMatch(/\.site-header \{[^}]*margin-inline: calc\(50% - 50vw\)/);
    expect(TOKENS).toContain('--page-max');
  });

  it('defines shared .site-header / .site-nav / .site-footer classes', () => {
    expect(TOKENS).toContain('.site-header');
    expect(TOKENS).toContain('.site-nav');
    expect(TOKENS).toContain('.site-footer');
    expect(TOKENS).toContain('.site-brand .brand-mark');
  });
});

describe('renderNav', () => {
  it('emits the logo mark and the whole-word bharatlas wordmark', () => {
    const html = renderNav('catalog');
    expect(html).toContain('<a class="site-brand"');
    expect(html).toContain('class="brand-mark"');
    expect(html).toContain('<span class="brand-name">bharatlas</span>');
    expect(html).toContain('India&#39;s open atlas');
  });

  it('marks the current page for assistive tech (aria-current), which the active style keys on', () => {
    const html = renderNav('take-part');
    expect(html).toMatch(/href="\/take-part" aria-current="page"/);
    expect(html).not.toMatch(/href="\/about"[^>]*aria-current/);
    expect(TOKENS).toContain('.site-nav a[aria-current]');
    expect(html).not.toContain('data-active');
  });

  it('renders every link in NAV_LINKS', () => {
    const html = renderNav('catalog');
    for (const l of NAV_LINKS) {
      expect(html).toContain(`href="${l.href}"`);
      expect(html).toContain(`>${l.label}</a>`);
    }
  });

  it('does not include github in nav (moved to footer)', () => {
    const html = renderNav('catalog');
    expect(html).not.toContain('github.com');
  });

  it('keeps internal links target-less', () => {
    const html = renderNav('catalog');
    expect(html).toMatch(/href="\/docs"[^>]*>API &amp; MCP<\/a>/);
    expect(html).not.toMatch(/href="\/preview"[^>]*target="_blank"/);
  });

  // collect is part of bharatlas: a new tab would drop people out of the
  // installed app with no way back (audit P8).
  it('opens collect in the same window', () => {
    expect(renderNav('catalog')).toMatch(/<a href="https:\/\/collect\.bharatlas\.com">Collect<\/a>/);
  });

  // Owner, 2026-12-05: the button leads to Take part (add, request, support, grants), not straight to Add a map.
  it('follows the mockup: Layers, Collect, API & MCP, About, then a "Take part" button', () => {
    const html = renderNav('layers');
    expect(NAV_LINKS.map((l: { label: string }) => l.label)).toEqual(['Home', 'Layers', 'Collect', 'API &amp; MCP', 'About']);
    expect(html).toMatch(/<a class="nav-cta" href="\/take-part"[^>]*>Take part<\/a>/);
    expect(html).toMatch(/href="\/layers" aria-current="page">Layers</);
  });

  // Layers is /layers since the list moved off the home page, so Home is its own
  // link (not only the logo), active on the home page and nowhere else.
  it('has a Home link, distinct from Layers, active only on the home page', () => {
    expect(renderNav('home')).toMatch(/<a href="\/" aria-current="page">Home<\/a>/);
    expect(renderNav('home')).not.toMatch(/href="\/layers"[^>]*aria-current/);
    expect(renderNav('layers')).not.toMatch(/<a href="\/"[^>]*aria-current/);
  });

  it('marks API & MCP active on both the docs and the MCP page', () => {
    expect(renderNav('mcp')).toMatch(/href="\/docs" aria-current="true"/);
    expect(renderNav('docs')).toMatch(/href="\/docs" aria-current="page"/);
  });

  it('marks Take part active on its page, and on Add a map (one of its parts)', () => {
    expect(renderNav('take-part')).toMatch(/class="nav-cta" href="\/take-part" aria-current="page"/);
    expect(renderNav('preview')).toMatch(/class="nav-cta" href="\/take-part" aria-current="true"/);
  });

  it('can leave out the install-button script (edge-rendered pages have no /src)', () => {
    expect(renderNav('community')).toContain('/src/install.ts');
    expect(renderNav('community', { installScript: false })).not.toContain('/src/install.ts');
  });

  it('emits a unique active marker even when no key matches', () => {
    const html = renderNav('nonexistent');
    expect(html).not.toContain('aria-current');
  });
});

describe('FOOTER', () => {
  it('credits urbanmorph + links code repo + pdgi', () => {
    expect(FOOTER).toContain('urbanmorph');
    expect(FOOTER).toContain('github.com/urbanmorph/geodata');
    expect(FOOTER).toContain('pdgi.org');
  });

  it('links the public status page, so it can be found from every page', () => {
    expect(FOOTER).toContain('<a href="https://status.bharatlas.com/">Status</a>');
  });

  it('says the data is open and credited, and that a few layers are non-commercial', () => {
    expect(FOOTER).toContain('Open data, credited to its source. A few layers are for non-commercial use only and say so.');
  });
});

describe('a11y names', () => {
  it('the phone menu is a real button named Menu that says whether the menu is open', () => {
    const nav = renderNav('home');
    expect(nav).toMatch(/<button type="button" class="nav-burger" aria-expanded="false" aria-controls="site-nav" aria-label="Menu">/);
    expect(nav).not.toContain('type="checkbox"');
    expect(nav).toContain('<script src="/nav-menu.js" defer></script>');
    // and on edge-rendered pages, which skip the /src install script
    expect(renderNav('community', { installScript: false })).toContain('<script src="/nav-menu.js" defer></script>');
  });

  it('the home code sample can be scrolled from the keyboard', () => {
    expect(readFileSync(resolve(__dirname, '../index.template.html'), 'utf8')).toMatch(/<pre class="ask-ai__code" tabindex="0"/);
  });
});

describe('sticky header', () => {
  it('the site header stays at the top while the page scrolls, above page content', () => {
    expect(TOKENS).toMatch(/\.site-header \{[^}]*position: sticky; top: 0;[^}]*z-index: var\(--z-sticky\)/);
  });

  it('anchor jumps land below the header (scroll-padding on the root)', () => {
    expect(TOKENS).toContain('--header-h:');
    expect(TOKENS).toMatch(/html \{[^}]*scroll-padding-top: var\(--header-h\)/);
  });

  it('sticky side panels sit below the header, not under it', () => {
    for (const page of ['layers', 'preview']) {
      const html = readFileSync(resolve(__dirname, `../${page}.template.html`), 'utf8');
      for (const m of html.matchAll(/position: sticky; top: ([^;]+);/g)) expect(m[1]).toContain('var(--header-h)');
    }
  });
});
