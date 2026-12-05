// A row that scrolls sideways (the /layers theme chips on phones) carries .is-end while its end is in
// view, so the CSS fades its right edge only while there is more to scroll to.
export function markScrollEnd(el: HTMLElement): void {
  const update = (): void => {
    el.classList.toggle('is-end', el.scrollLeft + el.clientWidth >= el.scrollWidth - 2);
  };
  el.addEventListener('scroll', update, { passive: true });
  addEventListener('resize', update, { passive: true });
  update();
}
