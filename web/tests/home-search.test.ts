// What the home search says when no layer, ward or town answers (home-search.ts, place-search.ts).
import { describe, it, expect } from 'vitest';
import { homeAnswer, homeAnswerHtml, bigPlacesHtml, placeInAddress, spellingOf, type HomeDeps, type LayerRow } from '../src/home-search';
import { placesOf, type Spot } from './helpers/place-files';

const spots: Spot[] = [
  ['lgd_states', 'Goa', '', [73.7, 14.9, 74.3, 15.8]],
  ['lgd_states', 'Gujarat', '', [68.1, 20.1, 74.5, 24.7]],
  ['lgd_districts', 'Lucknow', 'Uttar Pradesh', [80.5, 26.5, 81.2, 27.2]],
  ['lgd_districts', 'Krishna', 'Andhra Pradesh', [80.5, 15.7, 81.5, 16.7]],
  ['lgd_districts', 'Harda', 'Madhya Pradesh', [76.8, 21.9, 77.5, 22.6]],
  ['lgd_subdistricts', 'Lucknow', 'Lucknow, Uttar Pradesh', [80.7, 26.6, 81.1, 27]],
  ['sbm_wards', 'Nagar', 'Rajasthan', [77, 27.4, 77.1, 27.5]],
  ['wris_rivers', 'Krishna', 'Krishna', [73.8, 15.7, 81.2, 18]],
  ['lgd_villages', 'Bandakpur', 'Damoh, Damoh, Madhya Pradesh', [79.5, 23.8, 79.6, 23.9]],
  ['lgd_villages', 'Bandakpur', 'Gonda, Uttar Pradesh', [81.5, 27, 81.6, 27.1]],
  ['lgd_villages', 'Goa', 'Kendrapara, Odisha', [86, 20, 86, 20]],
  ['ir_stations', 'Nagaur', 'Rajasthan', [73.7, 27.2, 73.7, 27.2], 'NGO'],
];
const row = (id: string, title: string, primary: string, body = ''): LayerRow => ({ id, title, href: `/view/${id}`, primary, body });
const rows = [row('slides', 'Landslides', 'landslides landslide hazard'), row('crz', 'Coastal zones', 'coastal regulation zones crz2019 crz'),
  row('geo', 'Geology', 'geology rocks', 'map of rocks'), row('parks', 'National parks', 'national park wildlife'), row('north', 'Northern snow', 'landslide snow')];
const names = ['Goa', 'Gujarat', 'Lucknow', 'Krishna', 'Harda', 'Nagar', 'Ghansali', ...Array.from({ length: 14 }, (_, i) => `Town${i}x Nagar`)];
const { places, reads } = placesOf(spots);
const deps: HomeDeps = {
  places, rows, spelling: async () => spellingOf({ names, major: 5 }, rows),
  extents: { slides: [68, 8, 97, 37], crz: [68, 8, 97, 24], geo: [68, 8, 97, 37], parks: [68, 8, 97, 37], north: [73, 30, 80, 37] },
};
const ask = (q: string, layers = 0) => homeAnswer(q, deps, layers);
const said = async (q: string, layers = 0) => {
  const a = await ask(q, layers);
  return a && [a.kind, a.read, a.kind === 'places' ? a.places.map((p) => `${p.label} ${p.name}`).join() : a.kind === 'layers' ? `${a.place.name}: ${a.rows.map((r) => r.id)}` : a.kind === 'near' ? a.place.name : ''];
};

describe('a place by name', () => {
  it('lists the biggest first, and reads no villages when a big place has the name', async () => {
    reads.length = 0;
    expect(await said('goa')).toEqual(['places', 'goa', 'State Goa']);
    expect(reads).not.toContain('small');
    expect(await said('lucknow')).toEqual(['places', 'lucknow', 'District Lucknow,Taluka or tehsil Lucknow']);
  });
  it('finds a village by where it is, short or in a long line', async () => {
    const a = await ask('bandakpur, damoh');
    expect(a).toMatchObject({ kind: 'places', places: [{ context: 'Damoh, Damoh, Madhya Pradesh' }] });
    expect(await ask('village-bandakpur tehsil-damoh district-damoh madhya pradesh')).toMatchObject({ kind: 'places', places: [{ context: 'Damoh, Damoh, Madhya Pradesh' }] });
  });
  it('takes the kind of place from the search', async () => {
    expect(await said('krishna river')).toEqual(['places', 'krishna river', 'River Krishna']);
    expect(await said('lucknow taluk')).toEqual(['places', 'lucknow taluk', 'Taluka or tehsil Lucknow']);
  });
  it('does not read a short word as a station code', async () => {
    expect(await ask('ngo')).toBeNull();
  });
  it('beside layers, shows only a state, district or taluka of that very name', async () => {
    expect(await said('krishna', 3)).toEqual(['places', 'krishna', 'District Krishna']);
    expect(await ask('goa landslide', 2)).toBeNull();
  });
});

describe('a village and where it is', () => {
  const near = (q: string) => placeInAddress(q, places).then((ps) => ps.map((p) => p.context));
  it('is the village before the comma, not the town after it', async () => {
    expect(await near('Bandakpur, Gonda')).toEqual(['Gonda, Uttar Pradesh']);
    for (const q of ['Bandakpur', 'Bandakpur,', 'Lucknow, Uttar Pradesh', 'Some Colony, Damoh']) expect(await near(q), q).not.toContain('Damoh, Damoh, Madhya Pradesh');
  });
  it('shows beside a layer that only mentions the words, and one word reads no villages', async () => {
    expect(await said('bandakpur gonda', 1)).toEqual(['places', 'bandakpur gonda', 'Village Bandakpur']);
    reads.length = 0;
    expect(await ask('landslide', 4)).toBeNull();
    expect(reads).not.toContain('small');
  });
  it('keeps two villages of one name in a district apart', async () => {
    const two = placesOf([['lgd_villages', 'Abhirampur', 'Daspur - I, Medinipur West, West Bengal', [87, 22, 87, 22]],
      ['lgd_villages', 'Abhirampur', 'Narayangarh, Medinipur West, West Bengal', [87.3, 22.1, 87.3, 22.1]]]);
    expect(await two.places.find('abhirampur')).toHaveLength(2);
  });
  it('opens a town on the ward map that has it', () => {
    const town = { name: 'Asansol', context: 'West Bengal', bbox: [86.7, 23.6, 87.1, 23.8] as [number, number, number, number], via: '', layer: 'sbm_wards', label: 'Town', where: true };
    expect(homeAnswerHtml({ kind: 'places', read: 'asansol', places: [town] }, 'asansol', () => '/view/wb_amrut_wards?bbox=1')).toContain('/view/wb_amrut_wards?bbox=1');
  });
});

describe('a layer at a place', () => {
  it('opens the layers that cover it, there', async () => {
    const a = await ask('goa landslide');
    expect(await said('goa landslide')).toEqual(['layers', 'goa landslide', 'Goa: slides']); // not the one of the north
    expect(homeAnswerHtml(a, 'goa landslide')).toContain('href="/view/slides?find=Goa&amp;bbox=73.7%2C14.9%2C74.3%2C15.8&amp;area=1"');
  });
  it('lets go of a word only if some layer uses it', async () => {
    expect(await said('lucknow geology map')).toEqual(['layers', 'lucknow geology map', 'Lucknow: geo']);
    expect(await said('geology maidan lucknow')).toEqual(['near', 'geology maidan lucknow', 'Lucknow']);
  });
});

describe('spelling', () => {
  it('puts a slip right and says so', async () => {
    const a = await ask('licknow');
    expect(a).toMatchObject({ kind: 'places', read: 'Lucknow' });
    expect(homeAnswerHtml(a, 'licknow')).toContain('Showing "Lucknow" for "licknow"');
    expect(homeAnswerHtml(await ask('lucknow'), 'lucknow')).not.toContain('Showing');
    expect(await said('crz gujrat')).toEqual(['layers', 'crz Gujarat', 'Gujarat: crz']);
    expect(await said('nathional park')).toEqual(['reads', 'national park', '']);
  });
  it('never turns an unknown colony into a far town', async () => {
    expect(await ask('ghansoli sector 4')).toBeNull();
  });
  it('reads Indian scripts', async () => {
    expect(await said('\u0917\u094b\u0935\u093e')).toEqual(['places', 'Goa', 'State Goa']);
  });
});

describe('the nearest thing known', () => {
  it('is the district an address ends in, with the way to find a ward', async () => {
    const a = await ask('some colony lucknow');
    expect(a).toMatchObject({ kind: 'near', place: { name: 'Lucknow' } });
    expect(homeAnswerHtml(a, 'some colony lucknow')).toContain('data-find-ward');
    expect(homeAnswerHtml(a, 'x', () => '/view/wards_lucknow')).toContain('href="/view/wards_lucknow">View wards');
  });
  it('is never a name many places share', async () => {
    expect(await ask('some unknown nagar')).toBeNull();
  });
  it('gives nothing for half a word or a number', async () => {
    for (const q of ['go', '12', '24.597', '   ']) expect(await ask(q), q).toBeNull();
  });
  it('escapes what was typed', () => {
    expect(homeAnswerHtml({ kind: 'near', read: 'x', place: { name: '<b>', context: '', bbox: [1, 1, 1, 1], via: '', layer: 'l', label: 'District', where: true } }, '<i>')).not.toMatch(/<b>|<i>/);
  });
});

describe('a state or district beside a town or ward of its name', () => {
  // "Kolar" gave a Bhopal ward and Kolar town, and no way to the district (29 Dec 2026).
  it('is listed, opening the district on its map', async () => {
    const html = await bigPlacesHtml('Lucknow', places);
    expect(html).toContain('href="/view/lgd_districts?find=Lucknow');
    expect(html).toContain('Lucknow, Uttar Pradesh</a> <span class="ward-answer__kind">District</span>');
    expect(html.match(/<li>/g)).toHaveLength(1); // not its taluka
  });
  it('says nothing for a name that only starts like one, or is none', async () => {
    expect(await bigPlacesHtml('luck', places)).toBe('');
    expect(await bigPlacesHtml('Hussainabad', places)).toBe('');
  });
});
