// A requested layer's credit ("Requested by" on the list, "Curated by bharatlas at the request of"
// on the About panel) (a requested layer may be non-commercial, labelled like any other; owner 2026-12-05).
import { describe, expect, it } from 'vitest';
import {
  requestedBy, requestedByTagHtml, requestedByAboutHtml, requestedStripHtml, requestedFirst,
  supportedLayersThatAreNotOpen,
} from '../../shared/requested-by.mjs';
import catalog from '../../catalog.json';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const pesa = { id: 'scheduled_areas_fifth', licence: 'CC0-1.0', requested_by: { name: 'Sandilya MV' } };

describe('requested-by credit', () => {
  it('reads the requester, and nothing for a layer no one requested', () => {
    expect(requestedBy(pesa)).toEqual({ name: 'Sandilya MV', line: '', url: '', logo: '' });
    expect(requestedBy({ id: 'x' })).toBeNull();
    expect(requestedBy({ id: 'x', requested_by: { name: '  ' } })).toBeNull();
  });

  it('tags the list row "Requested by" and escapes the name', () => {
    expect(requestedByTagHtml(pesa)).toContain('Requested by Sandilya MV');
    expect(requestedByTagHtml({ id: 'x', requested_by: { name: '<b>A</b>' } })).toContain('&lt;b&gt;A&lt;/b&gt;');
    expect(requestedByTagHtml({ id: 'x' })).toBe('');
  });

  it('says "Curated by bharatlas at the request of" on the About panel, with the line only when given', () => {
    const html = requestedByAboutHtml(pesa);
    expect(html).toContain('Curated by bharatlas at the request of <span class="about-panel__req-name">Sandilya MV</span>');
    expect(html).not.toContain("/take-part#request");   // one link per panel: the support line (/take-part has the request form)
    expect(html).not.toContain('about-panel__req-line');
    expect(requestedByAboutHtml({ ...pesa, requested_by: { name: 'A', line: 'For gram sabhas' } }))
      .toContain('For gram sabhas');
    expect(requestedByAboutHtml({ id: 'x' })).toBe('');
  });
});

describe('an organisation credit: link and logo, both optional', () => {
  const altmo = { id: 't', licence: 'CC0-1.0', requested_by: { name: 'Altmo', url: 'https://www.altmo.app', logo: '/requesters/altmo.svg' } };

  it('keeps an https link and a logo we host as SVG, and drops anything else', () => {
    expect(requestedBy(altmo)).toMatchObject({ url: 'https://www.altmo.app', logo: '/requesters/altmo.svg' });
    const bad = requestedBy({ id: 't', requested_by: { name: 'A', url: 'javascript:alert(1)', logo: 'https://them.example/logo.png' } });
    expect(bad).toMatchObject({ url: '', logo: '' });
    expect(requestedBy({ id: 't', requested_by: { name: 'A', url: 'http://plain.example', logo: '/requesters/../x.svg' } }))
      .toMatchObject({ url: '', logo: '' });
  });

  it('links the name as a paid link and shows the logo on the About panel', () => {
    const html = requestedByAboutHtml(altmo);
    expect(html).toContain('at the request of <span class="about-panel__req-name"><a href="https://www.altmo.app" target="_blank" rel="sponsored noopener">Altmo</a></span>');
    // the name is already in the text, so the logo is decorative and not a second link to the same place
    expect(html).toMatch(/<img class="about-panel__req-logo" src="\/requesters\/altmo.svg" alt="" [^>]*>/);
    expect(html.match(/href="https:\/\/www.altmo.app"/g)).toHaveLength(1);
  });

  it('shows the name alone when there is no link or logo, and a logo without a link', () => {
    expect(requestedByAboutHtml(pesa)).not.toContain('<img');
    expect(requestedByAboutHtml(pesa)).toContain('at the request of <span class="about-panel__req-name">Sandilya MV</span></p>');
    const logoOnly = requestedByAboutHtml({ id: 't', requested_by: { name: 'Altmo', logo: '/requesters/altmo.svg' } });
    expect(logoOnly).toContain('<img class="about-panel__req-logo"');
    expect(logoOnly).toContain('at the request of <span class="about-panel__req-name">Altmo</span></p>');
  });

  it('keeps the list tag to text: no link or logo on every row', () => {
    expect(requestedByTagHtml(altmo)).toBe('<span class="badge req-badge">Requested by Altmo</span>');
  });

  it('every logo a catalog layer names is an SVG in web/public/requesters', () => {
    for (const l of (catalog as { layers: { requested_by?: { logo?: string } }[] }).layers) {
      const logo = l.requested_by?.logo;
      if (logo) expect(existsSync(fileURLToPath(new URL(`../public${logo}`, import.meta.url))), logo).toBe(true);
    }
  });

  it('requester logos are SVGs that change fill for dark mode and carry no script or outside reference', () => {
    const dir = fileURLToPath(new URL('../public/requesters/', import.meta.url));
    for (const f of readdirSync(dir)) {
      expect(f).toMatch(/^[a-z0-9-]+\.svg$/);
      const svg = readFileSync(dir + f, 'utf8');
      expect(svg, f).toContain('prefers-color-scheme:dark');
      expect(svg, f).not.toMatch(/<script|\bon[a-z]+=|href=|url\(/i);
    }
  });
});

describe('requested layers come first on /layers', () => {
  const layers = [
    { id: 'a', name: 'Alpha', licence: 'CC0-1.0' },
    { id: 'b', name: 'Beta <x>', licence: 'CC0-1.0', requested_by: { name: 'Altmo', url: 'https://www.altmo.app' } },
    { id: 'c', name: 'Gamma', licence: 'CC0-1.0', requested_by: { name: 'Sandilya MV' } },
  ];

  it('lists the requested layers at the top, each opening its map with who asked', () => {
    const html = requestedStripHtml(layers);
    expect(html).toContain('id="requested"');
    expect(html).toContain('<a class="req-strip__item" href="/view/b"><span class="req-strip__name">Beta &lt;x&gt;</span><span class="req-strip__by">Requested by Altmo</span></a>');
    expect(html).toContain('href="/view/c"');
    expect(html).not.toContain('/view/a');
    // the requester's own link stays on the About panel: one link per item here
    expect(html).not.toContain('altmo.app');
  });

  it('titles each item as the page does (the level label)', () => {
    expect(requestedStripHtml(layers, (l) => `Label ${l.id}`)).toContain('<span class="req-strip__name">Label c</span>');
  });

  it('renders nothing when no layer was requested', () => {
    expect(requestedStripHtml([layers[0]])).toBe('');
  });

  it('puts a level holding a requested layer ahead of the others, keeping their order otherwise', () => {
    const byLevel = { l1: [layers[0]], l2: [layers[1]], l3: [layers[0]], l4: [layers[0], layers[2]] };
    expect(requestedFirst(['l1', 'l2', 'l3', 'l4'], byLevel)).toEqual(['l2', 'l4', 'l1', 'l3']);
  });
  // Owner, 2026-12-09: the pecking order is supported, then requested, then curated only.
  const supported = { id: 's', name: 'Sigma', licence: 'CC0-1.0', supported_by: [{ name: 'Org', until: '2099-12-31' }] };
  const anonymous = { id: 'g', name: 'Gujarat seats', licence: 'CC-BY-4.0', requested_by: { anonymous: true } };

  it('lists the newest first within each group (first published date, fetched_at)', () => {
    const old1 = { ...layers[1], fetched_at: '2026-11-01T00:00:00+00:00' };
    const new1 = { ...anonymous, fetched_at: '2026-12-09T00:00:00+00:00' };
    const mid = { ...layers[2], fetched_at: '2026-11-28T00:00:00+00:00' };
    const sOld = { ...supported, id: 's1', fetched_at: '2026-10-01T00:00:00+00:00' };
    const sNew = { ...supported, id: 's2', fetched_at: '2026-12-01T00:00:00+00:00' };
    const order = [...requestedStripHtml([old1, sOld, mid, new1, sNew]).matchAll(/href="\/view\/(\w+)"/g)].map((m) => m[1]);
    expect(order).toEqual(['s2', 's1', 'g', 'c', 'b']);
  });

  it('puts supported layers first in the strip, then requested ones, keeping their order otherwise', () => {
    const html = requestedStripHtml([layers[1], anonymous, supported, layers[2]]);
    const order = [...html.matchAll(/href="\/view\/(\w+)"/g)].map((m) => m[1]);
    expect(order).toEqual(['s', 'b', 'g', 'c']);
    expect(html).toContain('Requested and supported layers');
  });

  it('puts a level with a supported layer before one with only requested layers, then the rest', () => {
    const byLevel = { l1: [layers[0]], l2: [layers[1]], l3: [supported], l4: [layers[0]] };
    expect(requestedFirst(['l1', 'l2', 'l3', 'l4'], byLevel)).toEqual(['l3', 'l2', 'l1', 'l4']);
  });

  it('counts a request whose requester gave no name: listed as "Requested", never "Requested by"', () => {
    expect(requestedBy(anonymous)).toMatchObject({ name: '', anonymous: true });
    expect(requestedByTagHtml(anonymous)).toBe('<span class="badge req-badge">Requested</span>');
    expect(requestedStripHtml([anonymous])).toContain('<span class="req-strip__by">Requested</span>');
    expect(requestedByAboutHtml(anonymous)).toContain('Curated by bharatlas on request');
    expect(requestedByAboutHtml(anonymous)).not.toContain('request of');
    expect(requestedFirst(['l1', 'l2'], { l1: [layers[0]], l2: [anonymous] })).toEqual(['l2', 'l1']);
    // anything else without a name is still no request
    expect(requestedBy({ id: 'x', requested_by: { anonymous: 'yes' } })).toBeNull();
  });
});

describe('a requested layer may be non-commercial', () => {
  // Owner, 2026-12-05: requests are free, so a requested layer follows the same licence policy as any other
  // layer (non-commercial allowed, labelled). Only support keeps the any-use rule (supported-by.test.ts).
  it('a requested non-commercial layer is not flagged by the support check', () => {
    expect(supportedLayersThatAreNotOpen([{ id: 'nc', licence: 'CC-BY-NC-4.0', requested_by: { name: 'A' } }])).toEqual([]);
  });
});
