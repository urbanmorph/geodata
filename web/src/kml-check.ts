// A KML too big for Google My Maps is asked about before it downloads (owner, 2026-12-11).
// My Maps imports a KML of up to 5 MB and 2,000 rows (support.google.com/mymaps/answer/3024836);
// someone who took the 58 MB wildlife KML there reported "cant access on google" (req_28vHuhFS6T).
// Other formats show their size and download straight away. The note also says what bharatlas
// is for: the map here shows the whole layer, and a filtered part of it can go to My Maps.
//
// Wired on any `a[download][data-fmt="kml"]` carrying data-bytes and data-rows (the map's Download
// menu and About panel, the /layers rows); the filtered export asks through confirmKml directly.
import { escapeHtml as esc, fmtBytes, fmtInt } from '../../shared/format.mjs';

export const MY_MAPS_BYTES = 5 * 1024 * 1024;
export const MY_MAPS_ROWS = 2000;

type Over = { bytes?: number; rows?: number };
type Info = { bytes: number | null; rows: number | null; mapHref?: string };

/** Which My Maps limit a KML passes (its size, its rows, or both), or null when it fits or isn't known. */
export function kmlOverMyMaps(bytes: number | null, rows: number | null): Over | null {
  const over: Over = {};
  if (bytes != null && bytes > MY_MAPS_BYTES) over.bytes = bytes;
  if (rows != null && rows > MY_MAPS_ROWS) over.rows = rows;
  return over.bytes || over.rows ? over : null;
}

/** The dialog's text: what the file is, the My Maps limits, and what to do instead. */
export function kmlNoteHtml({ bytes, rows, mapHref }: Info): string {
  const size = [bytes != null ? fmtBytes(bytes) : '', rows != null ? `${fmtInt(rows)} rows` : ''].filter(Boolean).join(' with ');
  const map = mapHref
    ? `<a href="${esc(mapHref)}">View map</a> on bharatlas shows all of it, with every field, and can filter it to a part (one state, say) that you can download for My Maps.`
    : 'View map on bharatlas (this page) shows all of it, with every field. To take part of it to My Maps, filter it here (one state, say) and download that.';
  return `<p>This KML is ${esc(size)}. Google My Maps opens a KML of up to 5 MB and 2,000 rows, so it won't open there.</p><p>${map}</p>`;
}

let dialog: HTMLDialogElement | null = null;

// The pages' tokens and buttons (shared-chrome.mjs); the box itself is styled here, once, for every page it opens on.
const STYLE = '.kml-check{max-width:min(32rem,calc(100vw - 2*var(--sp-4)));padding:var(--sp-6);border:var(--border-edge);' +
  'border-radius:var(--radius-md);background:var(--bg-elevated);color:var(--fg);box-shadow:var(--shadow);font:inherit}' +
  '.kml-check::backdrop{background:color-mix(in srgb,var(--edge) 45%,transparent)}' +
  '.kml-check h2{margin:0 0 var(--sp-3);font-size:var(--fs-xl);letter-spacing:-.02em}' +
  '.kml-check p{margin:0 0 var(--sp-3);line-height:var(--lh-base)}' +
  '.kml-check__acts{display:flex;flex-wrap:wrap;gap:var(--sp-3);margin-top:var(--sp-5)}';

/** Ask about a KML over the My Maps limits; resolves true to download it anyway. Resolves true at once when it fits. */
export function confirmKml(info: Info, doc: Document = document): Promise<boolean> {
  if (!kmlOverMyMaps(info.bytes, info.rows)) return Promise.resolve(true);
  if (!dialog || !dialog.isConnected) {
    if (!doc.getElementById('kml-check-css')) {
      const style = doc.createElement('style');
      style.id = 'kml-check-css';
      style.textContent = STYLE;
      doc.head.appendChild(style);
    }
    dialog = doc.createElement('dialog');
    dialog.className = 'kml-check';
    dialog.setAttribute('aria-labelledby', 'kml-check-title');
    doc.body.appendChild(dialog);
  }
  const d = dialog;
  d.innerHTML = '<h2 id="kml-check-title">Too big for Google My Maps</h2>' + kmlNoteHtml(info) +
    '<div class="kml-check__acts"><button type="button" class="btn btn--fill" data-act="download">Download anyway</button>' +
    '<button type="button" class="btn btn--line" data-act="cancel">Cancel</button></div>';
  return new Promise((resolve) => {
    const done = (ok: boolean) => {
      d.removeEventListener('close', onClose);
      if (d.open) d.close();
      resolve(ok);
    };
    const onClose = () => done(false); // Esc
    d.addEventListener('close', onClose);
    d.querySelector('[data-act="download"]')!.addEventListener('click', () => done(true), { once: true });
    d.querySelector('[data-act="cancel"]')!.addEventListener('click', () => done(false), { once: true });
    if (typeof d.showModal === 'function') d.showModal(); else d.setAttribute('open', '');
    d.querySelector<HTMLButtonElement>('[data-act="cancel"]')!.focus();
  });
}

const num = (v: string | undefined): number | null => (v && /^\d+$/.test(v) ? Number(v) : null);
const passing = new WeakSet<HTMLAnchorElement>();
const wired = new WeakSet<Document>();

/** Hold a click on a too-big KML link until the dialog says go; then the same link is clicked through once.
 *  Wiring the same document again does nothing. */
export function wireKmlCheck(root: Document = document): void {
  if (wired.has(root)) return;
  wired.add(root);
  root.addEventListener('click', (e) => {
    const a = (e.target as Element | null)?.closest?.<HTMLAnchorElement>('a[download][data-fmt="kml"]');
    if (!a) return;
    if (passing.has(a)) { passing.delete(a); return; }
    const info = { bytes: num(a.dataset.bytes), rows: num(a.dataset.rows), mapHref: a.dataset.map };
    if (!kmlOverMyMaps(info.bytes, info.rows)) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    void confirmKml(info, root).then((ok) => {
      if (!ok) return;
      passing.add(a);
      a.click();
    });
  }, true);
}
