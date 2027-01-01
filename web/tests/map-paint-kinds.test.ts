import { describe, expect, it } from 'vitest';
import { DATA_POINT, pointColor } from '../src/map-paint';

describe('points on a layer coloured by kind', () => {
  it('take the colour the legend shows', () => {
    const spec = { column: 'kind', label: 'Kind', classes: [{ value: 'Mine', color: '#112233' }] };
    expect(pointColor(spec as never)).toEqual(['match', ['get', 'kind'], 'Mine', '#112233', 'rgba(0,0,0,0)']);
  });
  it('stay navy on every other layer', () => expect(pointColor(null)).toBe(DATA_POINT));
});
