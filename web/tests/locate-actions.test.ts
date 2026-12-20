import { describe, it, expect } from 'vitest';
import { buildFeatureFilter, shareUrl, parseAtParam, parseBboxParam, skyUrl } from '../src/locate-actions';

describe('buildFeatureFilter', () => {
  it('matches a feature on all its scalar properties', () => {
    expect(buildFeatureFilter({ KGISWardNo: 150, KGISWardName: 'Shanthala Nagar' })).toEqual([
      'all',
      ['==', ['get', 'KGISWardNo'], 150],
      ['==', ['get', 'KGISWardName'], 'Shanthala Nagar'],
    ]);
  });

  it('skips non-scalar / object values', () => {
    const f = buildFeatureFilter({ name: 'X', bbox: [1, 2, 3, 4], meta: { a: 1 }, n: 7 }) as unknown[];
    expect(f).toEqual(['all', ['==', ['get', 'name'], 'X'], ['==', ['get', 'n'], 7]]);
  });

  it('returns null when there is nothing to match on (never match-all)', () => {
    expect(buildFeatureFilter({})).toBeNull();
    expect(buildFeatureFilter({ geom: [1, 2], meta: {} })).toBeNull();
  });

  it('matches only on properties the tiles carry (nearest mode reads the parquet, which has more columns)', () => {
    expect(buildFeatureFilter({ name: 'X', distance_m: 120, notes: 'n' }, new Set(['name']))).toEqual([
      'all', ['==', ['get', 'name'], 'X'],
    ]);
    expect(buildFeatureFilter({ distance_m: 120 }, new Set(['name']))).toBeNull();
  });
});

describe('shareUrl', () => {
  it('builds a /view/<id>?at= link at ~1m precision', () => {
    expect(shareUrl('https://bharatlas.com', 'wards_bengaluru_bbmp_2022', 12.97161, 77.59456))
      .toBe('https://bharatlas.com/view/wards_bengaluru_bbmp_2022?at=12.97161,77.59456');
  });
  it('encodes the layer id', () => {
    expect(shareUrl('https://bharatlas.com', 'c_a/b', 12.5, 77.5)).toContain('/view/c_a%2Fb?at=');
  });
});

describe('parseAtParam', () => {
  it('parses a valid in-India coord', () => {
    expect(parseAtParam('12.9716,77.5946')).toEqual({ lat: 12.9716, lng: 77.5946 });
  });
  it('rejects malformed / out-of-India / missing', () => {
    expect(parseAtParam(null)).toBeNull();
    expect(parseAtParam('12.9716')).toBeNull();
    expect(parseAtParam('abc,def')).toBeNull();
    expect(parseAtParam('51.5,-0.12')).toBeNull(); // London, outside India bbox
    expect(parseAtParam('12.9716,77.5946,5')).toBeNull();
  });
});

describe('parseBboxParam: a link that opens the map framed on a place (a town from the home search)', () => {
  it('reads west,south,east,north inside India', () => {
    expect(parseBboxParam('73.787,15.45,73.881,15.507')).toEqual([73.787, 15.45, 73.881, 15.507]);
  });
  it('rejects malformed, inverted, outside India, too big or missing', () => {
    expect(parseBboxParam(null)).toBeNull();
    expect(parseBboxParam('')).toBeNull();
    expect(parseBboxParam('73.7,15.4,73.8')).toBeNull();
    expect(parseBboxParam('73.7,15.4,73.8,15.5,1')).toBeNull();
    expect(parseBboxParam('a,b,c,d')).toBeNull();
    expect(parseBboxParam('73.9,15.4,73.8,15.5')).toBeNull(); // west east of east
    expect(parseBboxParam('73.7,15.5,73.8,15.4')).toBeNull(); // south north of north
    expect(parseBboxParam('-0.2,51.4,0.1,51.6')).toBeNull(); // London
    expect(parseBboxParam('68,6,98,38')).toBeNull(); // all of India: that is the layer's own view
  });
});

describe('skyUrl: the sky over a located ward, on mugilu', () => {
  it('a ward layer links mugilu\'s page for the point, rounded to about 1 km', () => {
    // utm_* tags tell mugilu's analytics the visit came from a bharatlas ward lookup (the referrer
    // policy only sends the origin).
    expect(skyUrl('wards_jaipur', 26.912345, 75.787654)).toBe('https://mugilu.live/c/26.91,75.79?utm_source=bharatlas&utm_medium=ward_locate');
  });
  it('other layers get no link', () => {
    expect(skyUrl('lgd_districts', 26.9, 75.8)).toBeNull();
  });
});
