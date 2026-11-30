// A current layer can be supported (owner, 2026-11-30): a sponsor pays to keep it refreshed and fixed, and is
// credited "Supported by X" while the support lasts (until, inclusive). The layer stays open to everyone and
// keeps its source credits; a non-commercial or community layer cannot be supported.
import { describe, it, expect } from 'vitest';
import {
  supportedBy, requestedByTagHtml, supportedByAboutHtml, requestedStripHtml, requestedFirst, supportLinkHtml,
  creditedLayersThatAreNotOpen,
} from '../../shared/requested-by.mjs';
import catalog from '../../catalog.json';

const day = new Date('2026-12-01T10:00:00+05:30');
const wards = { id: 'wards_bengaluru', licence: 'CC0-1.0',
  supported_by: { name: 'Janaagraha', url: 'https://www.janaagraha.org', until: '2027-11-30' } };

describe('supportedBy', () => {
  it('gives the credit while the support lasts, and nothing after or without an end date', () => {
    expect(supportedBy(wards, day)).toEqual({ name: 'Janaagraha', line: '', url: 'https://www.janaagraha.org', logo: '',
      until: '2027-11-30' });
    expect(supportedBy(wards, new Date('2027-11-30T23:00:00+05:30'))).not.toBeNull();   // the last day counts
    expect(supportedBy(wards, new Date('2027-12-01T00:30:00+05:30'))).toBeNull();
    expect(supportedBy({ id: 'x', supported_by: { name: 'A' } }, day)).toBeNull();
    expect(supportedBy({ id: 'x', supported_by: { name: 'A', until: 'soon' } }, day)).toBeNull();
    expect(supportedBy({ id: 'x' }, day)).toBeNull();
  });
});

describe('the credit', () => {
  it('tags the /layers row', () => {
    expect(requestedByTagHtml(wards, day)).toBe('<span class="badge req-badge">Supported by Janaagraha</span>');
  });

  it('says on the About panel who supports it, with their marked link, apart from the sources', () => {
    const html = supportedByAboutHtml(wards, day);
    expect(html).toContain('Supported by <span class="about-panel__req-name"><a href="https://www.janaagraha.org" target="_blank" rel="sponsored noopener">Janaagraha</a></span>');
    expect(html).toContain('<a href="/docs#support">Support a layer</a>');
    expect(html).not.toMatch(/curated|request of/i);
    expect(supportedByAboutHtml({ id: 'x' }, day)).toBe('');
    expect(supportedByAboutHtml(wards, new Date('2028-01-01'))).toBe('');
  });

  it('puts supported layers in the strip at the top of /layers and first in their theme', () => {
    const plain = { id: 'a', name: 'A', licence: 'CC0-1.0' };
    const html = requestedStripHtml([plain, wards], (l) => l.id, day);
    expect(html).toContain('<span class="req-strip__by">Supported by Janaagraha</span>');
    expect(html).toContain('Requested and supported layers');
    expect(requestedFirst(['l1', 'l2'], { l1: [plain], l2: [wards] }, day)).toEqual(['l2', 'l1']);
  });
});

describe('only open, curated layers can be credited', () => {
  it('flags a requested or supported layer that is non-commercial or a community layer', () => {
    expect(creditedLayersThatAreNotOpen([
      wards,
      { id: 'nc', licence: 'CC-BY-NC-4.0', supported_by: { name: 'A', until: '2027-01-01' } },
      { id: 'c_x', provenance: 'community', licence: 'CC0-1.0', supported_by: { name: 'A', until: '2027-01-01' } },
      { id: 'r_nc', licence: 'CC-BY-4.0', non_commercial: true, requested_by: { name: 'B' } },
      { id: 'free', licence: 'CC-BY-NC-4.0' },
    ])).toEqual(['nc', 'c_x', 'r_nc']);
  });

  it('holds for every layer in the catalog', () => {
    expect(creditedLayersThatAreNotOpen((catalog as { layers: object[] }).layers)).toEqual([]);
  });
});

describe('a way to support a layer from its About panel', () => {
  it('links an open, curated layer no one supports to the form, with the layer picked', () => {
    expect(supportLinkHtml({ id: 'lgd_states', licence: 'CC0-1.0', provenance: 'curated' }, day))
      .toBe('<p class="about-panel__support"><a href="/docs?support=lgd_states#support">Support this layer</a></p>');
  });
  it('offers nothing on a supported, non-commercial or community layer', () => {
    expect(supportLinkHtml(wards, day)).toBe('');
    // any part non-commercial is enough: a dual licence, or a reviewed terms flag over an open-looking licence
    expect(supportLinkHtml({ id: 'mixed', licence: 'CC0-1.0 / CC-BY-NC-4.0' }, day)).toBe('');
    expect(supportLinkHtml({ id: 'nrsc', licence: 'NRSC terms', non_commercial: true }, day)).toBe('');
    expect(supportLinkHtml({ id: 'nc', licence: 'CC-BY-NC-4.0' }, day)).toBe('');
    expect(supportLinkHtml({ id: 'c_x', licence: 'CC0-1.0', provenance: 'community' }, day)).toBe('');
  });
});
