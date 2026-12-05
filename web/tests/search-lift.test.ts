// @vitest-environment happy-dom
// Home search on a phone (mobile audit P5): focusing the box scrolls it to just under the sticky header,
// so its results and the "Add it" offer stay above the keyboard. Wider screens are left alone; reduced
// motion jumps instead of gliding.
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { liftOnFocus } from '../src/search-lift';

function setup({ phone = true, reduce = false } = {}) {
  document.body.innerHTML = '<header class="site-header"></header><div class="search-wrap"><input id="q"></div>';
  const header = document.querySelector<HTMLElement>('.site-header')!;
  const wrap = document.querySelector<HTMLElement>('.search-wrap')!;
  header.getBoundingClientRect = () => ({ height: 60 } as DOMRect);
  wrap.getBoundingClientRect = () => ({ top: 388 } as DOMRect);
  vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width') ? phone : q.includes('reduce') ? reduce : false }));
  const scrollTo = vi.fn();
  vi.stubGlobal('scrollTo', scrollTo);
  const input = document.querySelector<HTMLInputElement>('#q')!;
  liftOnFocus(input, wrap);
  return { input, scrollTo };
}

describe('liftOnFocus', () => {
  beforeEach(() => vi.unstubAllGlobals());

  it('on a phone, scrolls the box to just under the header', () => {
    const { input, scrollTo } = setup();
    input.dispatchEvent(new Event('focus'));
    expect(scrollTo).toHaveBeenCalledWith({ top: 388 + window.scrollY - 60 - 8, behavior: 'smooth' });
  });

  it('with reduced motion, jumps', () => {
    const { input, scrollTo } = setup({ reduce: true });
    input.dispatchEvent(new Event('focus'));
    expect(scrollTo.mock.calls[0][0].behavior).toBe('auto');
  });

  it('leaves wider screens alone', () => {
    const { input, scrollTo } = setup({ phone: false });
    input.dispatchEvent(new Event('focus'));
    expect(scrollTo).not.toHaveBeenCalled();
  });
});
