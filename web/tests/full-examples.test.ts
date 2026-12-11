// @vitest-environment happy-dom
import { describe, it, expect } from 'vitest';
import { rotateFullExamples } from '../src/home-hero';

// "all 665 wildlife areas, all 10,843 hospitals and every ward open in full": the two examples are
// picked at random on each visit from the layers too big for Google My Maps, like the "Try:" pills
// (owner, 2026-12-11). The page ships with two fixed ones, so it reads the same without JS.
const pool = [
  { href: '/view/gs_wildlife', text: '665 wildlife areas' },
  { href: '/view/nhp_hospitals', text: '10,843 hospitals' },
  { href: '/view/udise_schools', text: '14,71,000 schools' },
  { href: '/view/lgd_villages', text: '6,40,000 villages' },
];
const para = () => {
  document.body.innerHTML = `<p class="hero__full" data-pool='${JSON.stringify(pool).replace(/'/g, '&#39;')}'>` +
    'all <a data-full-ex href="/view/gs_wildlife">665 wildlife areas</a>, all <a data-full-ex href="/view/nhp_hospitals">10,843 hospitals</a> and every ward</p>';
  return document.querySelector<HTMLElement>('.hero__full')!;
};
const shown = (p: HTMLElement) => [...p.querySelectorAll<HTMLAnchorElement>('a[data-full-ex]')].map((a) => [a.getAttribute('href'), a.textContent]);

describe('rotateFullExamples', () => {
  it('shows two different layers from the pool, linked to their maps', () => {
    const p = para();
    rotateFullExamples(p, () => 0); // a fixed "random": the shuffle puts the pool's later items first
    const s = shown(p);
    expect(s).toHaveLength(2);
    expect(new Set(s.map(([h]) => h)).size).toBe(2);
    for (const [h, t] of s) expect(pool).toContainEqual({ href: h, text: t });
  });
  it('different randomness, different picks; the sentence around them stays', () => {
    const a = para(); rotateFullExamples(a, () => 0);
    const b = para(); rotateFullExamples(b, () => 0.99);
    expect(shown(a)).not.toEqual(shown(b));
    expect(b.textContent).toMatch(/^all .+, all .+ and every ward$/);
  });
  it('leaves the page as built when the pool is missing or too small', () => {
    const p = para();
    p.setAttribute('data-pool', '[{"href":"/view/x","text":"1 x"}]');
    rotateFullExamples(p, () => 0);
    expect(shown(p)).toEqual([['/view/gs_wildlife', '665 wildlife areas'], ['/view/nhp_hospitals', '10,843 hospitals']]);
    p.setAttribute('data-pool', 'not json');
    expect(() => rotateFullExamples(p)).not.toThrow();
  });
});
