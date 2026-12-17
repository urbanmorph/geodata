// The bottom sheet every /c/<id> screen draws in (with its grab handle and the
// --sheet-h metric the map's buttons follow), its safety footer, and the photo
// questions on a form.
import { mapUrl } from './map-path';
import { type Field } from './schema/validate-record';
import { toast } from './toast';
import { wireSheetSwipe } from './sheet-swipe';
import { mountPhotoField, type PhotoField, type PhotoFieldOptions } from './photos/widget';
import { S } from './app-state';

// A grab handle — the first child of every collapsible bottom sheet.
const GRAB = '<button type="button" class="grab" aria-expanded="true" aria-label="Collapse or expand this panel"></button>';

/** A bottom sheet: the grab handle, its body (a form when `form` names one) and
 *  a footer, either the usual "← Back | primary" row or `foot`'s own markup. */
export function sheetHtml(body: string, o: { form?: string; back?: string | [id: string, label: string]; primary?: [id: string, label: string]; foot?: string } = {}): string {
  const [backId, backLabel] = typeof o.back === 'string' ? [o.back, '← Back'] : o.back ?? [];
  const foot = o.foot !== undefined ? `<div class="foot">${o.foot}</div>`
    : backId && o.primary ? `<div class="foot row"><button type="button" id="${backId}">${backLabel}</button><button class="primary" id="${o.primary[0]}" style="flex:1">${o.primary[1]}</button></div>`
      : '';
  return `<div class="sheet">${GRAB}${o.form ? `<form class="body" id="${o.form}">${body}</form>` : `<div class="body">${body}</div>`}${foot}</div>`;
}

// ── sheet metrics ────────────────────────────────────────────────────────
// Keep --sheet-h current so the crosshair + floating map buttons sit above the
// panel, and let the grab handle collapse the sheet to a peek (map takes over).
function setSheetVar(px: number): void {
  document.getElementById('app')?.style.setProperty('--sheet-h', `${Math.max(0, Math.round(px))}px`);
}
function updateSheetMetrics(): void {
  const sheet = document.querySelector('#panel .sheet, #panel .bar') as HTMLElement | null;
  if (!sheet) { setSheetVar(0); return; }
  if (sheet.classList.contains('collapsed')) {
    // match the CSS peek strip, so the crosshair/buttons line up with the handle
    setSheetVar(parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--peek-h')) || 30);
    return;
  }
  setSheetVar(sheet.getBoundingClientRect().height);
}
let sheetMetricsInstalled = false;
export function installSheetMetrics(): void {
  if (sheetMetricsInstalled) return;
  sheetMetricsInstalled = true;
  const appEl = document.getElementById('app')!;
  // Only the panel's content changes the sheet's height (not the map's own DOM).
  new MutationObserver(() => requestAnimationFrame(updateSheetMetrics)).observe(document.getElementById('panel') ?? appEl, { childList: true, subtree: true });
  const toggleSheet = (grab: Element): void => {
    const sheet = grab.closest('.sheet');
    const collapsed = sheet?.classList.toggle('collapsed') ?? false;
    grab.setAttribute('aria-expanded', String(!collapsed));
    // keep the grab operable, but pull the now-offscreen content out of the tab order
    sheet?.querySelectorAll('.body, .foot').forEach((el) => {
      if (collapsed) el.setAttribute('inert', ''); else el.removeAttribute('inert');
    });
    updateSheetMetrics();
  };
  // Tap the handle, or swipe it down / up (sheet-swipe.ts), to collapse / expand.
  wireSheetSwipe(appEl, toggleSheet);
  appEl.addEventListener('click', (e) => {
    const grab = (e.target as HTMLElement).closest('.grab');
    if (grab) toggleSheet(grab);
  });
  window.addEventListener('resize', () => requestAnimationFrame(updateSheetMetrics));
  requestAnimationFrame(updateSheetMetrics);
}

const TERMS = 'https://bharatlas.com/terms';
const PRIVACY = 'https://bharatlas.com/privacy';
// Content-safety: a report/takedown path (mailto, no accounts) + terms link.
export function safetyFooter(): string {
  const subject = encodeURIComponent(`Report: collect map ${S.ctx.id}`);
  const body = encodeURIComponent(`Reporting this map:\n${mapUrl(location.origin, S.ctx.id)}\n\nReason:\n`);
  return `<p class="hint" style="margin-top:12px">Public places and assets only, not people. <a href="mailto:sathya@urbanmorph.com?subject=${subject}&body=${body}">Report this map</a> · <a href="${TERMS}" target="_blank" rel="noopener">Terms</a> · <a href="${PRIVACY}" target="_blank" rel="noopener">Privacy</a></p>`;
}

// The Photo questions on a form, each mounted into its placeholder.
export function mountPhotoFields(root: HTMLElement, fields: Field[], dataSaver: boolean, per: (f: Field) => Partial<PhotoFieldOptions> = () => ({})): PhotoField[] {
  return fields.filter((f) => f.type === 'photo').map((f) =>
    mountPhotoField(root.querySelector<HTMLElement>(`[data-k="${f.key}"]`)!, f, { dataSaver, onError: (m) => toast(m, 'error'), ...per(f) }));
}
