// @vitest-environment happy-dom
// Audit P7: a ward map's About sheet held the whole ward table (369 rows on
// Greater Bengaluru, a 12,000 px scroll that buried "Support this layer"). The
// sheet folds it into "All N wards" with a filter box, and each ward is a
// button that flies the map to it. The crawlable table stays in the page's
// server-rendered article (functions/lib/view-dataset.ts), untouched.
import { describe, it, expect } from 'vitest';
import { wardListHtml, wardMatches, wireWardList } from '../src/ward-list';
import { wardRowFor } from '../src/locate-format';

const idx = {
  place: 'Greater Bengaluru', updated: '2026-05-26', nameLabel: 'Area', groupLabel: 'Corporation', numberCol: 'ward_id', groupCol: 'Corporation',
  rows: [
    { no: '1', name: 'Ramaswamy Palya', group: 'Central' },
    { no: '12', name: 'Halasuru', group: 'Central' },
    { no: '1', name: 'Kempapura', group: 'North' },
  ],
};

describe('wardListHtml', () => {
  const html = wardListHtml(idx);
  it('is a closed section named for the count', () => {
    expect(html).toMatch(/^<details class="ward-list">/);
    expect(html).not.toMatch(/<details[^>]*open/);
    expect(html).toContain('<summary class="ward-list__sum">All 3 wards</summary>');
  });
  it('has a labelled filter box', () => {
    expect(html).toMatch(/<label[^>]*>Find a ward[\s\S]*?<input type="search"[^>]*data-ward-filter/);
  });
  it('makes each ward a button that knows its row', () => {
    expect(html.match(/<button type="button" class="ward-list__row" data-ward="\d+"/g)).toHaveLength(3);
    expect(html).toContain('data-ward="2"');
    expect(html).toContain('Kempapura');
    expect(html).toContain('North');
  });
  it('keeps the source line', () => {
    expect(html).toContain('Source snapshot');
  });
  it('is empty with no ward index', () => {
    expect(wardListHtml(null)).toBe('');
    expect(wardListHtml({ ...idx, rows: [] })).toBe('');
  });
  it('escapes names', () => {
    expect(wardListHtml({ ...idx, rows: [{ no: '1', name: '<b>x</b>' }] })).not.toContain('<b>x</b>');
  });
  it('says "ward" for a single one', () => {
    expect(wardListHtml({ ...idx, rows: [idx.rows[0]] })).toContain('>All 1 ward<');
  });
});

describe('official names and localities', () => {
  const official = {
    updated: '2026-11-15', nameLocalLang: 'mr',
    namesSource: { what: 'Ward names', credit: 'State Election Commission, Maharashtra, 2015 ward formation', licence: 'CC-BY-4.0' },
    rows: [{ no: '1', name: 'Umbarde', nameLocal: 'उंबर्डे' }, { no: '114', name: '', nameLocal: 'भोपर- संदप' },
      { no: '3', name: '', localities: ['Sector 16', 'Sector 22'], areas: ['Osm'] }],
  };
  const html = wardListHtml(official);
  it('shows a local-script name after the English, marked with its language, and alone when there is no English', () => {
    expect(html).toContain('<span class="ward-list__name">Umbarde <span class="ward-list__local" lang="mr">उंबर्डे</span></span>');
    expect(html).toContain('<span class="ward-list__name"><span class="ward-list__local" lang="mr">भोपर- संदप</span></span>');
  });
  it('shows official localities before OpenStreetMap areas', () => {
    expect(html).toContain('<span class="ward-list__name">Sector 16, Sector 22</span>');
  });
  it('credits the names once', () => {
    expect(html.match(/Ward names: State Election Commission, Maharashtra, 2015 ward formation \(CC-BY-4.0\)\./g)).toHaveLength(1);
  });
  it('finds a ward by its local name or a locality', () => {
    expect(wardMatches(official.rows[1], 'संदप')).toBe(true);
    expect(wardMatches(official.rows[2], 'sector 22')).toBe(true);
  });
});

describe('wardMatches', () => {
  const [a, b, c] = idx.rows;
  it('matches everything on an empty box', () => {
    expect(wardMatches(a, '')).toBe(true);
    expect(wardMatches(a, '   ')).toBe(true);
  });
  it('matches a number from its start', () => {
    expect(wardMatches(a, '1')).toBe(true);
    expect(wardMatches(b, '1')).toBe(true);
    expect(wardMatches(b, '12')).toBe(true);
    expect(wardMatches(a, '12')).toBe(false);
    expect(wardMatches(b, 'ward 12')).toBe(true);
    expect(wardMatches(b, '2')).toBe(false);
  });
  it('matches a name anywhere, ignoring case', () => {
    expect(wardMatches(c, 'kempa')).toBe(true);
    expect(wardMatches(c, 'PURA')).toBe(true);
    expect(wardMatches(a, 'kempa')).toBe(false);
  });
  it('matches the group and OpenStreetMap areas too', () => {
    expect(wardMatches(c, 'north')).toBe(true);
    expect(wardMatches({ no: '5', name: '', areas: ['Indiranagar', 'Domlur'] }, 'domlur')).toBe(true);
  });
});

describe('wardRowFor: the row a map feature is', () => {
  it('finds the row by number and, where numbers repeat, by group', () => {
    expect(wardRowFor({ ward_id: '1', Corporation: 'North' }, idx)).toBe(2);
    expect(wardRowFor({ ward_id: 1, Corporation: 'Central' }, idx)).toBe(0);
    expect(wardRowFor({ ward_id: '12.0', Corporation: 'Central' }, idx)).toBe(1);
  });
  it('reads a number inside a name', () => {
    const hyd = { numberCol: 'ward', numberFrom: '^(\\d+)\\s*-\\s*(.*)$', rows: [{ no: '91', name: 'Khairatabad' }] };
    expect(wardRowFor({ ward: '91 - Khairatabad' }, hyd)).toBe(0);
  });
  it('is -1 for another ward, or a layer without a number column', () => {
    expect(wardRowFor({ ward_id: '99', Corporation: 'North' }, idx)).toBe(-1);
    expect(wardRowFor({ other: '1' }, idx)).toBe(-1);
    expect(wardRowFor({ ward_id: '1' }, { rows: idx.rows })).toBe(-1);
  });
});

describe('wireWardList', () => {
  it('filters the rows as one types, says how many, and picks a row by its index', () => {
    const root = document.createElement('div');
    root.innerHTML = wardListHtml(idx);
    const picked: number[] = [];
    wireWardList(root, idx.rows, (r) => picked.push(r));
    const input = root.querySelector<HTMLInputElement>('[data-ward-filter]')!;
    const type = (v: string) => { input.value = v; input.dispatchEvent(new Event('input')); };
    const count = () => root.querySelector('[data-ward-count]')!.textContent;
    type('kempa');
    const shown = [...root.querySelectorAll('li')].filter((li) => !li.hidden);
    expect(shown).toHaveLength(1);
    expect(count()).toBe('1 of 3');
    shown[0].querySelector('button')!.click();
    expect(picked).toEqual([2]);
    type('zzz');
    expect(count()).toBe('No ward matches');
    type('');
    expect([...root.querySelectorAll('li')].every((li) => !li.hidden)).toBe(true);
    expect(count()).toBe('');
  });
});
