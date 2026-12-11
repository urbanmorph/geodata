import { describe, it, expect } from 'vitest';
import { queryTokens, matchesAll, expandAliases, buildPrimaryHaystack } from '../../shared/search.mjs';

const finds = (hay: string, q: string) => matchesAll(hay.toLowerCase(), queryTokens(q));

describe('queryTokens: filler words', () => {
  it('drops filler words from a question', () => {
    expect(queryTokens('which ward am I in?')).toEqual(['ward']);
    expect(queryTokens('hospitals near me')).toEqual(['hospitals']);
  });
  it('keeps the words when nothing else is left', () => {
    expect(queryTokens('my')).toEqual(['my']);
  });
});

describe('matchesAll: a query word starts a word of the haystack', () => {
  it('"my ward" no longer finds Mysuru without a ward', () => {
    expect(finds('mysuru city corporation', 'my ward')).toBe(false);
    expect(finds('mysuru wards', 'my ward')).toBe(true);
  });
  it('"dam" does not match inside "andaman"', () => {
    expect(finds('andaman and nicobar islands', 'dam')).toBe(false);
    expect(finds('dams (wris)', 'dam')).toBe(true);
  });
  it('a prefix still finds the word as you type', () => {
    expect(finds('hospitals (nhp)', 'hosp')).toBe(true);
  });
  it('a plural finds its singular', () => {
    expect(finds('wetland inventory', 'wetlands')).toBe(true);
    expect(finds('slum colony', 'colonies')).toBe(true);
    expect(finds('flood event', 'floods')).toBe(true);
  });
  it("a plural's singular must be a whole word: \"states\" is not \"stat...\", \"lakes\" is not Lakshadweep", () => {
    expect(finds('police station areas', 'states')).toBe(false);
    expect(finds('lakshadweep islands', 'lakes')).toBe(false);
    expect(finds('lakes (wris)', 'lakes')).toBe(true);
    expect(finds('box', 'boxes')).toBe(true);
  });
  it('curly apostrophes and ward-number words are filler too', () => {
    expect(queryTokens('what\u2019s my ward')).toEqual(['ward']);
    expect(queryTokens('ward no 9 ahmedabad')).toEqual(['ward', '9', 'ahmedabad']);
  });
  it('a word of one or two letters must be whole', () => {
    expect(finds('nhp hospitals', 'nh')).toBe(false);
    expect(finds('nh national highways', 'nh')).toBe(true);
  });
  it('works in Gujarati script', () => {
    expect(finds('જિલ્લા પંચાયત બેઠકો', 'પંચાયત')).toBe(true);
  });
});

describe('expandAliases: keys are whole words', () => {
  it('a district layer is found by zilla, and no longer by court words', () => {
    const out = expandAliases('Districts (2026) district').toLowerCase();
    expect(out).toContain('zilla');
    expect(out).not.toContain('court');
  });
  it('"subdistrict" does not pick up the district synonyms', () => {
    const out = expandAliases('Sub-districts subdistrict').toLowerCase();
    expect(out).toContain('tehsil');
    expect(out).not.toContain('zilla');
  });
  it('"economy" and "soil" do not pick up the eco and SOI synonyms', () => {
    expect(expandAliases('economy of states')).not.toContain('pollution');
    expect(expandAliases('soil health')).toBe('soil health');
  });
  it('old city names and ward words reach a ward layer', () => {
    const out = expandAliases('Greater Bengaluru wards').toLowerCase();
    expect(out).toContain('bangalore');
    expect(out).toContain('corporator');
  });
});

describe('buildPrimaryHaystack: tags count as what the layer is', () => {
  it('holds the title, level, its tags and the tags of the layers sharing its row', () => {
    const hay = buildPrimaryHaystack({ label: 'Seismic zones', level: 'seismic_zone', tags: ['earthquake zone'], moreTags: [['bis 1893']] });
    expect(hay).toContain('earthquake zone');
    expect(hay).toContain('bis 1893');
    expect(hay).toContain('seismic zones');
  });
});
