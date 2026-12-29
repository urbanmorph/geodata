// /preview makes its map while the map's box is hidden, so the map does not know its size. It
// learned it a moment after the file was framed, so now and then (MapLibre 4 and 5) the file
// landed small in a corner. The map is told its size just before it frames the file.
import { readFileSync } from 'node:fs';
import { describe, it, expect } from 'vitest';

describe('/preview frames the file by the size of the map on screen', () => {
  it('resizes the map before fitting it', () => {
    const src = readFileSync(new URL('../src/preview.ts', import.meta.url), 'utf8');
    const body = src.slice(src.indexOf('function renderOnMap'));
    const fn = body.slice(0, body.indexOf('\n}\n'));
    expect(fn).toMatch(/map\.resize\(\);[\s\S]*map\.fitBounds\(/);
  });
});
