// Home search on a phone: the on-screen keyboard covers the lower half of the screen, where the results
// and the "Add it" offer open. Focusing the box scrolls it to just under the sticky header so they stay
// in view. Wider screens are left alone; reduced motion jumps instead of gliding.
const GAP = 8;

export function liftOnFocus(input: HTMLElement, box: HTMLElement): void {
  input.addEventListener('focus', () => {
    if (!matchMedia('(max-width: 640px)').matches) return;
    const header = document.querySelector('.site-header')?.getBoundingClientRect().height ?? 0;
    const top = box.getBoundingClientRect().top + scrollY - header - GAP;
    if (Math.abs(top - scrollY) < 4) return;
    scrollTo({ top, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  });
}
