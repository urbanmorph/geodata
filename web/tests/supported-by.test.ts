// A current layer can be supported (owner, 2026-12-04): each Rs 1,000 supports one layer for a year, and any
// number of people can support the same layer. Each is credited "Supported by X" while their year lasts (until,
// inclusive). The layer stays open to everyone and keeps its source credits; a non-commercial or community
// layer cannot be supported.
import { describe, it, expect } from 'vitest';
import {
  supportedBy, requestedByTagHtml, supportedByAboutHtml, requestedStripHtml, requestedFirst, supportLinkHtml,
  supportedLayersThatAreNotOpen,
} from '../../shared/requested-by.mjs';
import catalog from '../../catalog.json';

const day = new Date('2026-12-01T10:00:00+05:30');
const wards = { id: 'wards_bengaluru', licence: 'CC0-1.0',
  supported_by: [{ name: 'Org A', url: 'https://a.example', until: '2027-11-30' }, { name: 'Org B', until: '2027-06-30' }] };

describe('supportedBy', () => {
  it('gives each supporter whose year lasts, and drops each as their year ends', () => {
    expect(supportedBy(wards, day)).toEqual([{ name: 'Org A', url: 'https://a.example', until: '2027-11-30' },
      { name: 'Org B', url: '', until: '2027-06-30' }]);
    expect(supportedBy(wards, new Date('2027-06-30T23:00:00+05:30')).map((s) => s.name)).toEqual(['Org A', 'Org B']);   // the last day counts
    expect(supportedBy(wards, new Date('2027-07-01T00:30:00+05:30')).map((s) => s.name)).toEqual(['Org A']);
    expect(supportedBy(wards, new Date('2027-12-01T00:30:00+05:30'))).toEqual([]);
  });
  it('ignores a supporter without a name or an end date, and a layer with none', () => {
    expect(supportedBy({ id: 'x', supported_by: [{ name: 'A' }, { name: 'B', until: 'soon' }, { until: '2099-01-01' }] }, day)).toEqual([]);
    expect(supportedBy({ id: 'x' }, day)).toEqual([]);
    expect(supportedBy({ id: 'x', supported_by: null }, day)).toEqual([]);
  });
});

describe('the credit', () => {
  it('tags the /layers row', () => {
    expect(requestedByTagHtml(wards, day)).toBe('<span class="badge req-badge">Supported by Org A, Org B</span>');
  });

  it('says on the About panel who supports it, with their marked link, apart from the sources', () => {
    const html = supportedByAboutHtml(wards, day);
    expect(html).toContain('Supported by <span class="about-panel__req-name"><a href="https://a.example" target="_blank" rel="sponsored noopener">Org A</a>, Org B</span>');
    expect(html).not.toContain('/take-part#support');   // the panel's one support link is supportLinkHtml
    expect(html).not.toMatch(/curated|request of/i);
    expect(supportedByAboutHtml({ id: 'x' }, day)).toBe('');
    expect(supportedByAboutHtml(wards, new Date('2028-01-01'))).toBe('');
  });

  it('puts supported layers in the strip at the top of /layers and first in their theme', () => {
    const plain = { id: 'a', name: 'A', licence: 'CC0-1.0' };
    const html = requestedStripHtml([plain, wards], (l) => l.id, day);
    expect(html).toContain('<span class="req-strip__by">Supported by Org A, Org B</span>');
    expect(html).toContain('Requested and supported layers');
    expect(requestedFirst(['l1', 'l2'], { l1: [plain], l2: [wards] }, day)).toEqual(['l2', 'l1']);
  });
});

describe('only open, curated layers can be supported', () => {
  it('flags a supported layer that is non-commercial or a community layer, not a requested one', () => {
    expect(supportedLayersThatAreNotOpen([
      wards,
      { id: 'nc', licence: 'CC-BY-NC-4.0', supported_by: [{ name: 'A', until: '2027-01-01' }] },
      { id: 'c_x', provenance: 'community', licence: 'CC0-1.0', supported_by: [{ name: 'A', until: '2020-01-01' }] },
      { id: 'r_nc', licence: 'CC-BY-4.0', non_commercial: true, requested_by: { name: 'B' } },
      { id: 'free', licence: 'CC-BY-NC-4.0' },
    ])).toEqual(['nc', 'c_x']);
  });

  it('holds for every layer in the catalog', () => {
    expect(supportedLayersThatAreNotOpen((catalog as { layers: object[] }).layers)).toEqual([]);
  });
});

describe('a way to support a layer from its About panel', () => {
  const link = (id: string) => '<p class="about-panel__support">Does this layer matter to you? ' +
    `<a href="/take-part?support=${id}#support">Support it</a>, from Rs 1,000 a year.</p>`;
  // support is an experiment, not a fee (owner, 2026-12-09): never "costs", always "from"
  it('invites support from Rs 1,000 a year and links to the form with the layer picked, on any open, curated layer', () => {
    expect(supportLinkHtml({ id: 'lgd_states', licence: 'CC0-1.0', provenance: 'curated' })).toBe(link('lgd_states'));
    // supported or requested already: anyone else can still support it
    expect(supportLinkHtml(wards)).toBe(link('wards_bengaluru'));
    expect(supportLinkHtml({ id: 'r', licence: 'CC0-1.0', requested_by: { name: 'C' } })).toBe(link('r'));
  });
  it('offers nothing on a non-commercial or community layer', () => {
    // any part non-commercial is enough: a dual licence, or a reviewed terms flag over an open-looking licence
    expect(supportLinkHtml({ id: 'mixed', licence: 'CC0-1.0 / CC-BY-NC-4.0' })).toBe('');
    expect(supportLinkHtml({ id: 'nrsc', licence: 'NRSC terms', non_commercial: true })).toBe('');
    expect(supportLinkHtml({ id: 'nc', licence: 'CC-BY-NC-4.0' })).toBe('');
    expect(supportLinkHtml({ id: 'c_x', licence: 'CC0-1.0', provenance: 'community' })).toBe('');
  });
});
