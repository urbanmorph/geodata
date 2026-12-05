// @vitest-environment happy-dom
// /layers theme chips scroll sideways on phones; the right edge fades until the row's end is in view
// (mobile audit polish 5). markScrollEnd keeps .is-end on the row in step with its scroll.
import { describe, it, expect } from 'vitest';
import { markScrollEnd } from '../src/scroll-end';

function row(scrollWidth: number, clientWidth: number) {
  const el = document.createElement('nav');
  Object.defineProperty(el, 'scrollWidth', { value: scrollWidth });
  Object.defineProperty(el, 'clientWidth', { value: clientWidth });
  return el;
}

describe('markScrollEnd', () => {
  it('a row that fits is at its end (no fade)', () => {
    const el = row(300, 300);
    markScrollEnd(el);
    expect(el.classList.contains('is-end')).toBe(true);
  });

  it('a row that overflows fades until scrolled to the end', () => {
    const el = row(900, 300);
    markScrollEnd(el);
    expect(el.classList.contains('is-end')).toBe(false);
    el.scrollLeft = 600;
    el.dispatchEvent(new Event('scroll'));
    expect(el.classList.contains('is-end')).toBe(true);
    el.scrollLeft = 100;
    el.dispatchEvent(new Event('scroll'));
    expect(el.classList.contains('is-end')).toBe(false);
  });
});
