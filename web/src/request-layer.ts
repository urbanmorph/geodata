// The "Request a layer" form on /docs (#request): posts to /api/request-layer. Nothing is paid here; the
// owner replies by email after checking the layer can be built. A search that found nothing links here with
// ?q=, which fills in the request. The same form asks to support a current layer (docs#support): an About
// panel's "Support a layer" link adds ?support=<id>, which picks it.
import { supportedBy } from '../../shared/requested-by.mjs';
import { layerIsNonCommercial } from '../../shared/licences.mjs';
import { LEVEL_META } from '../../shared/level-meta.mjs';

type Fields = { what: string; place: string; source: string; name: string; email: string; support: string };
type CatalogLike = { layers: { id: string; level?: string; source?: string; licence?: string; non_commercial?: boolean; provenance?: string;
  supported_by?: { name?: string; until?: string } | null }[]; level_meta?: Record<string, { label?: string }> };

const MAX_Q = 200;

/** What a ?q= search fills in, and the layer a ?support= link picks. */
export function prefill(search: string): { what: string; q: string; support: string } {
  const p = new URLSearchParams(search);
  const q = (p.get('q') || '').trim().slice(0, MAX_Q);
  const support = (p.get('support') || '').trim();
  return { what: q, q, support: /^[a-z0-9_]{1,80}$/.test(support) ? support : '' };
}

/** The layers that can be supported now: open (never non-commercial), curated (a community layer belongs to its
 *  author) and not supported by anyone today; by their title, with the source after a comma where layers
 *  share a title (States from LGD, Survey of India and Bhuvan). */
export function supportableLayers(catalog: CatalogLike, now = new Date()): { id: string; label: string }[] {
  const meta = LEVEL_META as Record<string, { label?: string }>;
  const title = (l: CatalogLike['layers'][number]) => {
    const lvl = l.level || l.id;
    return catalog.level_meta?.[lvl]?.label || meta[lvl]?.label || l.id;
  };
  const shared = new Map<string, number>();
  for (const l of catalog.layers) shared.set(title(l), (shared.get(title(l)) || 0) + 1);
  return catalog.layers
    .filter((l) => l.provenance !== 'community' && !layerIsNonCommercial(l) && !supportedBy(l, now))
    .map((l) => ({ id: l.id, label: (shared.get(title(l)) || 0) > 1 && l.source ? `${title(l)}, ${l.source}` : title(l) }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

/** The JSON body /api/request-layer reads. */
export function requestBody(f: Fields, q: string, token: string | null) {
  return { what: f.what.trim(), place: f.place.trim(), source: f.source.trim(), name: f.name.trim(),
    email: f.email.trim(), q, support: f.support, turnstile_token: token || '' };
}

const sentence = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1).replace(/\.?$/, '.') : s);

/** The server's answer as one message for the page. */
export function answerText(status: number, body: { reference?: string; message?: string; error?: string }) {
  if (status === 201 && body.reference) return { ok: true, text: `${body.message || 'Request received.'} Your reference: ${body.reference}` };
  if (body.error) return { ok: false, text: sentence(body.error) };
  return { ok: false, text: "We couldn't send your request. Please try again." };
}

/** Why the form can't send yet ('' when it can): no Turnstile token, so the server would refuse it. */
export function notReady(token: string | null): string {
  return token ? '' : 'The verification check is still loading. Try again in a moment.';
}

function wire(): void {
  const form = document.querySelector<HTMLFormElement>('#request-form');
  if (!form) return;
  const status = form.querySelector<HTMLElement>('#rq-status')!;
  const send = form.querySelector<HTMLButtonElement>('#rq-send')!;
  const captcha = form.querySelector<HTMLElement>('#rq-captcha')!;
  const field = (id: string) => form.querySelector<HTMLInputElement | HTMLTextAreaElement>(`#rq-${id}`)!;
  const { what, q, support } = prefill(location.search);
  if (what && !field('what').value) field('what').value = what;
  // the layer picker (a <select>), typed by what is used of it
  const picker = form.querySelector('#rq-layer') as (HTMLElement & { value: string; required: boolean;
    add(option: unknown): void }) | null;
  const kinds = form.querySelectorAll<HTMLInputElement>('input[name="kind"]');
  const supporting = () => form.querySelector<HTMLInputElement>('input[name="kind"]:checked')?.value === 'support';
  let listed = false;
  const fillPicker = async (pick = '') => {
    if (!picker || listed) return;
    listed = true;
    try {
      const cat = (await (await fetch('/catalog.json')).json()) as CatalogLike;
      for (const l of supportableLayers(cat)) picker.add(new Option(l.label, l.id, false, l.id === pick));
    } catch {
      listed = false;
    }
  };
  // A new layer needs its description; a supported one needs the layer chosen. Only the right fields show.
  const showKind = () => {
    const s = supporting();
    form.querySelectorAll<HTMLElement>('[data-kind]').forEach((el) => { el.hidden = el.dataset.kind !== (s ? 'support' : 'new'); });
    field('what').required = !s;
    if (picker) picker.required = s;
    if (s) void fillPicker();
  };
  kinds.forEach((k) => k.addEventListener('change', showKind));
  if (support) {
    const k = form.querySelector<HTMLInputElement>('input[name="kind"][value="support"]');
    if (k) k.checked = true;
    void fillPicker(support);
  }
  showKind();

  let token: string | null = null;
  let widget: unknown = null;
  const renderCaptcha = () => {
    // @ts-expect-error Cloudflare's global
    widget = window.turnstile?.render(captcha, { sitekey: captcha.dataset.sitekey ?? '',
      callback: (t: string) => { token = t; }, 'expired-callback': () => { token = null; } }) ?? null;
  };
  form.addEventListener('focusin', () => {
    if (widget || document.querySelector('script[data-turnstile]')) return;
    const s = document.createElement('script');
    s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
    s.async = true;
    s.dataset.turnstile = '';
    s.onload = renderCaptcha;
    document.head.appendChild(s);
  });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const wait = notReady(token);
    if (wait) {
      status.dataset.state = 'error';
      status.textContent = wait;
      return;
    }
    const s = supporting();
    const f = { what: s ? '' : field('what').value, place: s ? '' : field('place').value,
      source: s ? '' : field('source').value, name: field('name').value, email: field('email').value,
      support: s ? picker?.value || '' : '' };
    send.disabled = true;
    status.dataset.state = '';
    status.textContent = 'Sending…';
    let shown: { ok: boolean; text: string };
    try {
      const res = await fetch('/api/request-layer', { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify(requestBody(f, q, token)) });
      shown = answerText(res.status, await res.json().catch(() => ({})));
    } catch {
      shown = answerText(0, {});
    }
    status.dataset.state = shown.ok ? 'ok' : 'error';
    status.textContent = shown.text;
    send.disabled = false;
    if (shown.ok) {
      form.reset();
      showKind();
    }
    // @ts-expect-error Cloudflare's global
    if (widget != null) window.turnstile?.reset(widget);
    token = null;
  });
}

if (typeof document !== 'undefined') wire();
