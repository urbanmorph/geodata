// @vitest-environment happy-dom
// The Support card's layer list: a failed load says so (it used to fail silently, leaving an empty list), and the
// next try fills it.
import { describe, it, expect } from 'vitest';
import { fillLayerPicks } from '../src/request-layer';

const cat = { layers: [{ id: 'a', level: 'a', licence: 'CC0-1.0', provenance: 'curated' }, { id: 'b', level: 'b', licence: 'CC0-1.0', provenance: 'curated' }],
  level_meta: { a: { label: 'Alpha' }, b: { label: 'Beta' } } };

describe('fillLayerPicks', () => {
  it('lists the layers, the ?support= one first and ticked', async () => {
    const picks = document.createElement('div');
    expect(await fillLayerPicks(picks, 'b', async () => cat)).toBe(true);
    const boxes = [...picks.querySelectorAll('input')];
    expect(boxes.map((b) => [b.value, b.checked])).toEqual([['b', true], ['a', false]]);
  });

  it('a failed load says so plainly, and a retry replaces the message with the list', async () => {
    const picks = document.createElement('div');
    expect(await fillLayerPicks(picks, '', async () => { throw new Error("couldn't load the layer list"); })).toBe(false);
    expect(picks.textContent).toBe("Couldn't load the layer list. Try again.");
    expect(picks.querySelector('[role="alert"]')).not.toBeNull();
    expect(await fillLayerPicks(picks, '', async () => cat)).toBe(true);
    expect(picks.textContent).not.toMatch(/Couldn't/);
    expect(picks.querySelectorAll('input')).toHaveLength(2);
  });
});
