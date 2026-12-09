// @vitest-environment happy-dom
// Official ward names and locality lists (owner, "merge names", 2026-12-09): government lists for maps that carried
// only numbers, merged into the ward-index sidecars by scripts/build_wards_derived.py sidecars. Checked here on the
// real sidecars, the way prerender builds /ward-names.json, so a rebuild that loses them fails.
import { describe, it, expect } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { resolve } from 'node:path';
import { buildWardNames, findWards, wardNamesHtml } from '../src/ward-names';
import { wardListHtml } from '../src/ward-list';
import { buildWardTable, type WardIndex } from '../functions/lib/view-dataset';
import { WARD_PLACES } from '../functions/lib/ward-places';

const DIR = resolve(__dirname, '../public/ward-index');
const sidecars = readdirSync(DIR).filter((f) => f.endsWith('.json')).sort()
  .map((f) => JSON.parse(readFileSync(resolve(DIR, f), 'utf8')) as WardIndex);
const byId = (id: string) => sidecars.find((s) => s.id === id)!;
const index = buildWardNames(sidecars, [...Object.keys(WARD_PLACES), ...sidecars.map((s) => s.id)],
  Object.fromEntries(Object.entries(WARD_PLACES).map(([id, p]) => [id, p.city])));
const one = (q: string) => findWards(index, q).map((h) => `${h.name} | ${h.no} | ${h.city}`);

describe('the home search finds the official names', () => {
  it('Thane (2022 ward formation) and Kalyan-Dombivli (2015) by a place in the name', () => {
    expect(one('Kavesar')).toEqual(['Ovala, Bhainderpada, Vadavali, Kavesar | 1 | Thane']);
    expect(one('titwala ganesh mandir')).toEqual(['Titwala Ganesh Mandir | 10 | Kalyan-Dombivli']);
    expect(wardNamesHtml(findWards(index, 'Titwala Ganesh Mandir')))
      .toContain('Titwala Ganesh Mandir is <strong>ward 10</strong> in Kalyan-Dombivli');
  });
  it('Pimpri-Chinchwad by its prabhag name', () => {
    expect(one('Rupeenagar')).toEqual(['Rupeenagar - Talawade | 1 | Pimpri-Chinchwad']);
  });
  it('"Sector 22" in Chandigarh answers its ward, after any ward named so', () => {
    expect(one('sector 22 chandigarh')).toEqual(['Sector 22 | 3 | Chandigarh']);
    expect(one('Sector 22')).toContain('Sector 22 | 3 | Chandigarh');
    expect(wardNamesHtml(findWards(index, 'sector 22 chandigarh')))
      .toContain('Sector 22 is in <strong>ward 3</strong>, Chandigarh');
  });
  it('a Guwahati and a Gurugram locality answer their ward', () => {
    expect(one('Dahan Garigaon')).toEqual(['Dahan Garigaon | 1 | Guwahati']);
    expect(one('pandu nath basti')).toEqual(['Pandu Nath Basti | 7 | Guwahati']);
    expect(one('Carterpuri Village')).toEqual(['Carterpuri Village | 5 | Gurugram']);
  });
  it("leaves the live site's answers as they were", () => {
    expect(one('Hussainabad')).toEqual(['Hussainabad | 59 | Lucknow']);
    expect(one('husainabad lucknow')).toEqual(['Hussainabad | 59 | Lucknow']);
  });
  it('keeps /ward-names.json small: the locality index stays well under 40 KB gzipped', () => {
    const places = JSON.stringify(index.places ?? []);
    expect(gzipSync(places).length).toBeLessThan(15_000);
    expect(gzipSync(JSON.stringify(index)).length).toBeLessThan(60_000);
  });
});

describe('the About panel ward list', () => {
  const kdmc = wardListHtml(byId('wards_kalyan_dombivli'));
  it('shows the Marathi name after the English, and the Marathi alone where the gazette gives no English', () => {
    expect(kdmc).toContain('Umbarde, Wadeghar, Sapad <span class="ward-list__local" lang="mr">उंबर्डे, वाडेघर, सापाड</span>');
    expect(kdmc).toMatch(/Ward 114<\/span><span class="ward-list__name"><span class="ward-list__local" lang="mr">भोपर- संदप<\/span>/);
    expect(kdmc).toContain('माणेरे - वसार');
  });
  it('credits the names once, with their publisher, document and date', () => {
    expect(kdmc.match(/Ward names: State Election Commission, Maharashtra, 2015 ward formation/g)).toHaveLength(1);
    expect(kdmc).toContain('(CC-BY-4.0)');
    expect(wardListHtml(byId('wards_guwahati'))).toContain('Localities: Guwahati Municipal Corporation, delimitation of 60 wards');
  });
  it("lists a ward's official localities where it has no name", () => {
    expect(wardListHtml(byId('wards_chandigarh'))).toContain('<span class="ward-list__name">Sector 16, Sector 17, Sector 22</span>');
  });
  it('Kolkata and Navi Mumbai stay numbers only', () => {
    for (const id of ['wards_kolkata', 'wards_navi_mumbai', 'wards_vijayawada', 'wards_chennai', 'wards_patna']) {
      const s = byId(id);
      expect(s.namesSource, id).toBeUndefined();
      expect(s.rows.some((r) => r.name || r.nameLocal || r.localities?.length), id).toBe(false);
    }
    expect(index.wards.some(([li]) => ['wards_kolkata', 'wards_navi_mumbai'].includes(index.layers[li][0]))).toBe(false);
  });
});

describe("the page's ward table", () => {
  it('has the names, the local names, the localities and their credit', () => {
    const { html } = buildWardTable(byId('wards_kalyan_dombivli'));
    expect(html).toContain('Kalyan-Dombivli ward numbers and names');
    expect(html).toContain('<td>Shahad <span lang="mr">शहाड</span></td>');
    expect(html).toContain('Ward names: State Election Commission, Maharashtra');
    const ggn = buildWardTable(byId('wards_gurugram')).html;
    expect(ggn).toContain('<th scope="col">Localities</th>');
    expect(ggn).toContain('Carterpuri Village');
  });
});
