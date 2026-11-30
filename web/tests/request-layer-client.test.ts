// The /docs request form's logic: a search that found nothing fills in what was searched for, the request
// body carries every field and the Turnstile token, and the server's answer becomes one plain message.
import { describe, expect, it } from 'vitest';
import { prefill, requestBody, answerText, notReady, supportableLayers } from '../src/request-layer';

describe('request-layer form', () => {
  it('fills "what" from the search that found nothing (?q=), and nothing otherwise', () => {
    expect(prefill('?q=anganwadi%20pune')).toEqual({ what: 'anganwadi pune', q: 'anganwadi pune', support: '' });
    expect(prefill('')).toEqual({ what: '', q: '', support: '' });
    expect(prefill('?q=' + 'x'.repeat(500)).q.length).toBe(200);
  });

  it('sends every field, the search and the token', () => {
    expect(requestBody({ what: ' Schools ', place: 'Pune', source: '', name: '', email: 'a@b.in', support: '' }, 'anganwadi', 'tok'))
      .toEqual({ what: 'Schools', place: 'Pune', source: '', name: '', email: 'a@b.in', q: 'anganwadi', support: '',
        turnstile_token: 'tok' });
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

  it('offers only open, curated layers no one supports now, by their title', () => {
    const now = new Date('2026-12-01');
    const cat = {
      layers: [
        { id: 'b', level: 'b', licence: 'CC0-1.0', provenance: 'curated' },
        { id: 'a', level: 'a', licence: 'CC0-1.0', provenance: 'curated' },
        { id: 'nc', level: 'nc', licence: 'CC-BY-NC-4.0', provenance: 'curated' },
        { id: 'mixed', level: 'mixed', licence: 'CC0-1.0 / CC-BY-NC-4.0', provenance: 'curated' },
        { id: 'nrsc', level: 'nrsc', licence: 'NRSC terms', non_commercial: true, provenance: 'curated' },
        { id: 'c_x', level: 'c_x', licence: 'CC0-1.0', provenance: 'community' },
        { id: 'held', level: 'held', licence: 'CC0-1.0', provenance: 'curated', supported_by: { name: 'X', until: '2027-01-01' } },
        { id: 'lapsed', level: 'lapsed', licence: 'CC0-1.0', provenance: 'curated', supported_by: { name: 'X', until: '2026-01-01' } },
      ],
      level_meta: { a: { label: 'Alpha' }, b: { label: 'Beta' }, lapsed: { label: 'Gamma' } },
    };
    expect(supportableLayers(cat, now)).toEqual([{ id: 'a', label: 'Alpha' }, { id: 'b', label: 'Beta' }, { id: 'lapsed', label: 'Gamma' }]);
    // layers sharing a title (a built-in level's) are told apart by their source
    const states = { layers: [{ id: 'lgd_states', level: 'state', source: 'LGD', licence: 'CC0-1.0' },
      { id: 'soi_states', level: 'state', source: 'Survey of India', licence: 'CC0-1.0' }] };
    expect(supportableLayers(states, now).map((l) => l.label)).toEqual(['States (2024), LGD', 'States (2024), Survey of India']);
  });
});
