// "Useful" and "Report a problem" on every layer's map (owner, 2026-12-05): users, not bharatlas, judge the
// layers. The About panel shows both buttons and how many problems are open; the report form opens over the
// map, where a tap places an optional pin; after a download we ask once per layer whether it was useful.
// Server side: functions/api/layer-feedback/[id].ts.
import type { Map as MlMap, MapMouseEvent } from 'maplibre-gl';
import { escapeHtml as esc, fetchWithTimeout, isTimeout, TIMEOUT_MESSAGE } from './util';
import { lazyTurnstile, notReady, type Captcha } from './turnstile-lazy';

export type FeedbackLayer = { id: string; title: string };
type Feedback = { useful: number; myVote: 0 | 1; problems_open: number };
type Pin = { lat: number; lng: number } | null;
/** The map the form pins to, read when the form opens (null before the map is up). */
type MapOf = () => Pick<MlMap, 'on' | 'off' | 'getCenter'> | null;

const url = (id: string) => `/api/layer-feedback/${encodeURIComponent(id)}`;
const PROBLEM_MAX = 2000;
const THANKS_FALLBACK = "Thanks. We'll look at it. If you left an email, we'll tell you what we find.";

/** "N problems reported and being looked at", or '' when none is open. */
export function problemsLine(n: number): string {
  if (!n) return '';
  return `${n} ${n === 1 ? 'problem' : 'problems'} reported and being looked at`;
}

/** The About panel's block: the Useful toggle with its count, Report a problem, and the open problems line. */
export function feedbackHtml(): string {
  return `<div class="about-panel__feedback" data-feedback>` +
    `<button type="button" class="btn btn--line" data-useful aria-pressed="false">Useful ` +
    `<span class="about-panel__count" data-useful-count></span></button>` +
    `<button type="button" class="btn btn--line" data-report>Report a problem</button>` +
    `<p class="about-panel__problems" data-problems hidden></p></div>`;
}

/** Said on the document when the after-download question records a vote: { id, feedback }. */
const VOTED = 'layer-feedback:voted';

async function send(id: string, body: Record<string, unknown>): Promise<Response> {
  return fetchWithTimeout(url(id), { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
}

/** Fills the About panel's block from the server and wires its buttons. */
export async function wireFeedback(panel: HTMLElement, layer: FeedbackLayer, mapOf: MapOf): Promise<void> {
  const useful = panel.querySelector<HTMLButtonElement>('[data-useful]');
  const count = panel.querySelector<HTMLElement>('[data-useful-count]');
  const problems = panel.querySelector<HTMLElement>('[data-problems]');
  if (!useful || !count || !problems) return;
  const show = (f: Feedback) => {
    count.textContent = f.useful ? String(f.useful) : '';   // a bare "Useful" until the first vote
    useful.setAttribute('aria-pressed', f.myVote === 1 ? 'true' : 'false');
    problems.textContent = problemsLine(f.problems_open);
    problems.hidden = !f.problems_open;
  };
  // a Yes on the after-download question counts here too
  const onVoted = (e: Event) => {
    if (!panel.isConnected) { document.removeEventListener(VOTED, onVoted); return; }   // a closed layer's panel
    const d = (e as CustomEvent<{ id: string; feedback: Feedback }>).detail;
    if (d.id === layer.id) show(d.feedback);
  };
  document.addEventListener(VOTED, onVoted);
  useful.addEventListener('click', async () => {
    useful.disabled = true;
    try {
      const r = await send(layer.id, { kind: 'useful', vote: useful.getAttribute('aria-pressed') === 'true' ? 0 : 1 });
      if (r.ok) show(await r.json());
    } catch { /* the button stays as it was */ }
    useful.disabled = false;
  });
  panel.querySelector<HTMLButtonElement>('[data-report]')?.addEventListener('click', () => openReportForm(layer, mapOf));
  try {
    const r = await fetchWithTimeout(url(layer.id));
    if (r.ok) show(await r.json());
  } catch { /* the count stays blank */ }
}

/** The JSON body for a problem report: trimmed text, the pin rounded to about a metre (5 decimals). */
export function problemBody(what: string, email: string, pin: Pin, token: string | null) {
  const round = (n: number) => Math.round(n * 1e5) / 1e5;
  return { kind: 'problem', what: what.trim(), email: email.trim(), lat: pin ? round(pin.lat) : null,
    lng: pin ? round(pin.lng) : null, turnstile_token: token || '' };
}

let openForm: { close(): void } | null = null;
/** Draws the pin on the map (map.ts sets it: a MapLibre marker); null takes it away. */
let drawPin: (p: Pin) => void = () => {};
export function onPin(draw: (p: Pin) => void): void { drawPin = draw; }
/** Run as the report form opens (map.ts sets it: closes a phone sheet, whose scrim would take the map's taps). */
let beforeOpen: () => void = () => {};
export function onReportOpen(run: () => void): void { beforeOpen = run; }

/** Closes the report form; false when none was open (Escape then closes the map instead). */
export function closeReportForm(): boolean {
  if (!openForm) return false;
  openForm.close();
  return true;
}

/** Opens the report form over the map. While it is open, a tap on the map places the pin. */
export function openReportForm(layer: FeedbackLayer, mapOf: MapOf, captcha?: Captcha): void {
  closeReportForm();
  const opener = document.activeElement as HTMLElement | null;   // before beforeOpen may hide it
  beforeOpen();
  const host = document.getElementById('map') ?? document.body;
  const form = document.createElement('form');
  form.className = 'report-form';
  form.noValidate = false;
  form.setAttribute('aria-labelledby', 'report-title');
  form.innerHTML =
    `<button type="button" class="about-panel__close" data-close aria-label="Close">×</button>` +
    `<h2 class="report-form__title" id="report-title">Report a problem</h2>` +
    `<p class="report-form__layer">${esc(layer.title)}</p>` +
    `<label class="report-form__field">What's wrong? <span class="report-form__hint">For example: a boundary drawn wrong, ` +
    `a renamed ward, or data that is out of date</span>` +
    `<textarea name="what" required maxlength="${PROBLEM_MAX}" rows="4"></textarea></label>` +
    `<fieldset class="report-form__field report-form__pin"><legend>Where <span class="report-form__hint">Optional. ` +
    `Tap the map to place a pin</span></legend>` +
    `<p class="report-form__pin-status" data-pin-status aria-live="polite">No pin</p>` +
    `<button type="button" class="btn btn--line" data-pin-centre>Use the map centre</button> ` +
    `<button type="button" class="btn btn--line" data-pin-clear hidden>Remove the pin</button></fieldset>` +
    `<label class="report-form__field">Email <span class="report-form__hint">Optional. For our reply. Never shown, ` +
    `and deleted after 12 months</span><input type="email" name="email" maxlength="200" autocomplete="email" ` +
    `placeholder="you@example.com"></label>` +
    `<div class="report-form__captcha" data-captcha></div>` +
    `<button type="submit" class="btn btn--fill">Send report</button>` +
    `<p class="report-form__status" data-report-status role="status" tabindex="-1"></p>`;
  host.appendChild(form);

  const what = form.querySelector<HTMLTextAreaElement>('textarea')!;
  const email = form.querySelector<HTMLInputElement>('input[name="email"]')!;
  const status = form.querySelector<HTMLElement>('[data-report-status]')!;
  const pinStatus = form.querySelector<HTMLElement>('[data-pin-status]')!;
  const clear = form.querySelector<HTMLButtonElement>('[data-pin-clear]')!;
  const submit = form.querySelector<HTMLButtonElement>('button[type="submit"]')!;
  const sitekey = document.querySelector<HTMLElement>('[data-turnstile-sitekey]')?.dataset.turnstileSitekey ?? '';
  const turnstile = captcha ?? lazyTurnstile(form.querySelector<HTMLElement>('[data-captcha]')!, sitekey);
  if (!captcha) (turnstile as ReturnType<typeof lazyTurnstile>).load();

  let pin: Pin = null;
  const setPin = (p: Pin) => {
    pin = p;
    pinStatus.textContent = p ? `Pin at ${p.lat.toFixed(5)}, ${p.lng.toFixed(5)}` : 'No pin';
    clear.hidden = !p;
    drawPin(p);
  };
  const map = mapOf();
  const onTap = (e: Pick<MapMouseEvent, 'lngLat'>) => setPin({ lat: e.lngLat.lat, lng: e.lngLat.lng });
  map?.on('click', onTap as never);
  form.querySelector<HTMLButtonElement>('[data-pin-centre]')!.addEventListener('click', () => {
    const c = mapOf()?.getCenter();
    if (c) setPin({ lat: c.lat, lng: c.lng });
  });
  clear.addEventListener('click', () => setPin(null));

  const close = () => {
    map?.off('click', onTap as never);
    drawPin(null);
    form.remove();
    openForm = null;
    if (opener?.isConnected) opener.focus();
  };
  openForm = { close };
  form.querySelector('[data-close]')!.addEventListener('click', close);
  form.addEventListener('keydown', (e) => {
    if ((e as KeyboardEvent).key === 'Escape') { e.stopPropagation(); close(); }
  });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const wait = notReady(turnstile.token());
    if (wait) { status.dataset.state = 'error'; status.textContent = wait; return; }
    if (!what.value.trim()) { status.dataset.state = 'error'; status.textContent = "Say what's wrong."; what.focus(); return; }
    submit.disabled = true;
    status.dataset.state = '';
    status.textContent = 'Sending…';
    try {
      const r = await send(layer.id, problemBody(what.value, email.value, pin, turnstile.token()));
      const b = (await r.json().catch(() => ({}))) as { message?: string; error?: string };
      if (r.ok) {
        status.dataset.state = 'ok';
        status.textContent = b.message || THANKS_FALLBACK;
        what.value = '';
        setPin(null);
      } else {
        status.dataset.state = 'error';
        status.textContent = b.error ? b.error.charAt(0).toUpperCase() + b.error.slice(1) + '.' : "We couldn't send your report. Please try again.";
      }
    } catch (e) {
      status.dataset.state = 'error';
      status.textContent = isTimeout(e) ? TIMEOUT_MESSAGE : "We couldn't send your report. Please try again.";
    }
    turnstile.reset();
    submit.disabled = false;
    // the disabled button dropped focus: keep it in the form, on the answer
    status.focus();
  });
  what.focus();
}

// The question after a download: once per layer per person, remembered in localStorage (and on this page when
// the browser keeps nothing). It goes away on its own after a while, but not while someone is using it.
const ASKED = 'bharatlas:feedback-asked:';
const askedHere = new Set<string>();
const TOAST_MS = 12_000;

function askedBefore(id: string): boolean {
  if (askedHere.has(id)) return true;
  try { return localStorage.getItem(ASKED + id) === '1'; } catch { return false; }
}
function rememberAsked(id: string): void {
  askedHere.add(id);
  try { localStorage.setItem(ASKED + id, '1'); } catch { /* private mode: this page only */ }
}

/** Shows the after-download question for this layer, unless it was asked before; whether it showed. */
export function askAfterDownload(layer: FeedbackLayer, mapOf: MapOf): boolean {
  if (askedBefore(layer.id)) return false;
  rememberAsked(layer.id);
  document.querySelector('.fb-toast')?.remove();
  const toast = document.createElement('div');
  toast.className = 'fb-toast';
  toast.setAttribute('role', 'status');
  toast.innerHTML =
    `<p class="fb-toast__text" data-text>Downloading ${esc(layer.title)}. Was this layer useful?</p>` +
    `<div class="fb-toast__actions"><button type="button" class="btn btn--fill" data-yes>Yes</button>` +
    `<button type="button" class="btn btn--line" data-wrong>Something's wrong</button>` +
    `<button type="button" class="fb-toast__close" data-close aria-label="Close">Close</button></div>`;
  (document.getElementById('map') ?? document.body).appendChild(toast);

  let timer: ReturnType<typeof setTimeout> | undefined;
  let busy = false;
  let answered = false;   // after Yes it leaves in a moment, whatever focus does
  const dismiss = () => { clearTimeout(timer); toast.remove(); };
  const later = (ms = TOAST_MS) => {
    if (answered) return;
    clearTimeout(timer);
    timer = setTimeout(() => { if (!busy) dismiss(); }, ms);
  };
  const hold = () => { busy = true; clearTimeout(timer); };
  const release = () => { busy = false; later(); };
  toast.addEventListener('focusin', hold);
  toast.addEventListener('focusout', release);
  toast.addEventListener('mouseenter', hold);
  toast.addEventListener('mouseleave', release);
  toast.querySelector('[data-close]')!.addEventListener('click', dismiss);
  toast.querySelector('[data-wrong]')!.addEventListener('click', () => { dismiss(); openReportForm(layer, mapOf); });
  toast.querySelector('[data-yes]')!.addEventListener('click', async () => {
    toast.querySelector('.fb-toast__actions')!.remove();
    toast.querySelector('[data-text]')!.textContent = 'Thanks for saying so.';
    answered = true;
    clearTimeout(timer);
    timer = setTimeout(dismiss, 2500);
    try {
      const r = await send(layer.id, { kind: 'useful', vote: 1 });
      if (r.ok) document.dispatchEvent(new CustomEvent(VOTED, { detail: { id: layer.id, feedback: await r.json() } }));
    } catch { /* a lost vote is not worth an error */ }
  });
  later();
  return true;
}
