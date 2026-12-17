// The /docs request form's logic: a search that found nothing fills in what was searched for, the request
// body carries every field and the Turnstile token, and the server's answer becomes one plain message.
import { describe, expect, it } from 'vitest';
import { prefill, requestBody, answerText, notReady, supportableLayers, supportTotal } from '../src/request-layer';

describe('request-layer form', () => {
  it('fills "what" from the search that found nothing (?q=), and nothing otherwise', () => {
    expect(prefill('?q=anganwadi%20pune')).toEqual({ what: 'anganwadi pune', q: 'anganwadi pune', support: '' });
    expect(prefill('')).toEqual({ what: '', q: '', support: '' });
    expect(prefill('?q=' + 'x'.repeat(500)).q.length).toBe(200);
  });

  it('sends a new layer request with its fields, the search and the token', () => {
    expect(requestBody('new', { what: ' Schools ', place: 'Pune', source: '', use: ' A ward report ', name: '', email: 'a@b.in' },
      [], 'anganwadi', 'tok'))
      .toEqual({ kind: 'new', what: 'Schools', place: 'Pune', source: '', use: 'A ward report', name: '', email: 'a@b.in',
        q: 'anganwadi', turnstile_token: 'tok' });
  });

  it('sends a support request with its layers and no request fields', () => {
    expect(requestBody('support', { what: 'left over', place: 'x', source: 'y', use: 'z', name: ' Org A ', email: 'a@b.in' },
      ['a', 'b'], 'q', 'tok'))
      .toEqual({ kind: 'support', layers: ['a', 'b'], name: 'Org A', email: 'a@b.in', turnstile_token: 'tok' });
  });

  it('sends a grant with what to fund and the organisation', () => {
    expect(requestBody('grant', { what: ' Ward layers ', place: 'x', source: '', use: 'z', name: 'Example Foundation', email: 'a@b.in' },
      ['a'], 'q', 'tok'))
      .toEqual({ kind: 'grant', what: 'Ward layers', name: 'Example Foundation', email: 'a@b.in', turnstile_token: 'tok' });
  });

  it('turns the answer into one message: the reference on success, the reason otherwise', () => {
    expect(answerText(201, { reference: 'req_abc', message: 'Request received.' }))
      .toEqual({ ok: true, text: 'Request received. Your reference: req_abc' });
    expect(answerText(400, { error: 'an email address is needed for our reply' }))
      .toEqual({ ok: false, text: 'An email address is needed for our reply.' });
    expect(answerText(500, {})).toEqual({ ok: false, text: "We couldn't send your request. Please try again." });
  });
});

describe('sending before the check is ready', () => {
  it('waits for the verification check instead of sending a request that would be refused', () => {
    expect(notReady(null)).toBe('The verification check is still loading. Try again in a moment.');
    expect(notReady('tok')).toBe('');
  });
});

describe('supporting a current layer', () => {
  it("opens with the layer an About panel's link names (?support=)", () => {
    expect(prefill('?support=wards_bengaluru').support).toBe('wards_bengaluru');
    expect(prefill('?support=bad%20id').support).toBe('');
  });

  it('totals from Rs 1,000 a layer for a year: a starting point, not a price', () => {
    expect(supportTotal(0)).toBe('Choose the layers to support');
    expect(supportTotal(1)).toBe('1 layer for a year: from Rs 1,000');
    expect(supportTotal(12)).toBe('12 layers for a year: from Rs 12,000');
  });

  it('offers every open, curated layer by its title, supported or not (any number can support one)', () => {
    const cat = {
      layers: [
        { id: 'b', level: 'b', licence: 'CC0-1.0', provenance: 'curated' },
        { id: 'a', level: 'a', licence: 'CC0-1.0', provenance: 'curated' },
        { id: 'nc', level: 'nc', licence: 'CC-BY-NC-4.0', provenance: 'curated' },
        { id: 'mixed', level: 'mixed', licence: 'CC0-1.0 / CC-BY-NC-4.0', provenance: 'curated' },
        { id: 'nrsc', level: 'nrsc', licence: 'NRSC terms', non_commercial: true, provenance: 'curated' },
        { id: 'c_x', level: 'c_x', licence: 'CC0-1.0', provenance: 'community' },
        { id: 'held', level: 'held', licence: 'CC0-1.0', provenance: 'curated', supported_by: [{ name: 'X', until: '2027-01-01' }] },
        { id: 'lapsed', level: 'lapsed', licence: 'CC0-1.0', provenance: 'curated', supported_by: [{ name: 'X', until: '2026-01-01' }] },
      ],
      level_meta: { a: { label: 'Alpha' }, b: { label: 'Beta' }, lapsed: { label: 'Gamma' }, held: { label: 'Held' } },
    };
    expect(supportableLayers(cat).map((l) => l.id)).toEqual(['a', 'b', 'lapsed', 'held']);
    // layers sharing a title (a built-in level's) are told apart by their source
    const states = { layers: [{ id: 'lgd_states', level: 'state', source: 'LGD', licence: 'CC0-1.0' },
      { id: 'soi_states', level: 'state', source: 'Survey of India', licence: 'CC0-1.0' }] };
    expect(supportableLayers(states).map((l) => l.label)).toEqual(['States (2024), LGD', 'States (2024), Survey of India']);
  });
});
