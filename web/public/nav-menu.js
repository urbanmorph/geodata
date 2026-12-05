// The phone menu button (web/scripts/shared-chrome.mjs renderNav): opens and closes the header's links,
// says so with aria-expanded (the CSS shows the links and the ✕ from it), and Escape closes the menu
// with focus back on the button. A same-origin classic script, so the strict CSP allows it on every
// page, the edge-rendered ones included. Without it the footer still lists every page.
(() => {
  const btn = document.querySelector('.nav-burger');
  if (!btn) return;
  const set = (open) => btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  const isOpen = () => btn.getAttribute('aria-expanded') === 'true';
  btn.addEventListener('click', () => set(!isOpen()));
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || !isOpen()) return;
    set(false);
    btn.focus();
  });
})();
