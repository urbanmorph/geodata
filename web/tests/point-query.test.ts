// A point typed or pasted into a search box, and what the home search says of it.
import { afterEach, describe, it, expect, vi } from 'vitest';
import { pointIn } from '../src/point-query';
import { lookUpPoint, pointHtml } from '../src/point-answer';

describe('pointIn', () => {
  it.each([
    ['12.97, 77.59', 12.97, 77.59],
    ['12.9716 77.5946', 12.9716, 77.5946],
    ['77.59, 12.97', 12.97, 77.59],
    ['30.5294\u00b0 N, 79.0832\u00b0 E', 30.5294, 79.0832],
    ['14\u00b020\'10.3"N 76\u00b004\'30.5"E', 14.33619, 76.07514],
    ['https://www.google.com/maps/@19.076,72.8777,14z', 19.076, 72.8777],
    ['https://www.google.com/maps/place/X/@12.9716,77.5000,14z/data=!3d12.9352!4d77.6245', 12.9352, 77.6245],
  ])('%s', (text, lat, lng) => {
    const p = pointIn(text)!;
    expect(p.lat).toBeCloseTo(lat, 4);
    expect(p.lng).toBeCloseTo(lng, 4);
  });
  it('is no point: a name, one number, a place abroad, a version of a number', () => {
    for (const q of ['pune', '24.597', '51.5, -0.12', 'ward 12', '560034', 'https://maps.app.goo.gl/abc', '1.5, 2.5']) expect(pointIn(q), q).toBeNull();
  });
});

const f = (layer_id: string, properties: Record<string, unknown>) => ({ layer_id, level: '', feature: { properties } });
describe('the answer to a point', () => {
  afterEach(() => vi.unstubAllGlobals());
  it('names the ward first and links to it at the point', () => {
    const html = pointHtml({ lat: 12.93, lng: 77.62 }, [f('lgd_states', { STNAME: 'KARNATAKA' }), f('lgd_districts', { dtname: 'Bengaluru <b>' }), f('wards_x', { name: 'Koramangala' })]);
    expect(html).toContain('Ward: <strong>Koramangala</strong>');
    expect(html).toContain('District: Bengaluru &lt;b&gt;<br>State: KARNATAKA');
    expect(html).toContain('href="/view/wards_x?at=12.93');
  });
  it('says so when nothing covers it', () => {
    expect(pointHtml({ lat: 10, lng: 70 }, [])).toContain('No ward, village or district');
  });
  it('still answers when one of the two lookups fails, and fails when both do', async () => {
    const ok = { ok: true, json: async () => ({ results: { boundaries: [f('lgd_districts', { dtname: 'Pune' })] } }) };
    vi.stubGlobal('fetch', vi.fn(async (u: string) => (u.includes('layers=') ? { ok: false, status: 500 } : ok)));
    expect(await lookUpPoint({ lat: 18, lng: 73 })).toHaveLength(1);
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 500 })));
    await expect(lookUpPoint({ lat: 18, lng: 73 })).rejects.toThrow('500');
  });
});
