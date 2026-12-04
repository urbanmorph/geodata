// The one form on /docs (#request, #support, #grants): posts to /api/request-layer. Three kinds: request a new
// layer (free), support layers (Rs 1,000 a layer for a year, any number of supporters per layer), or a grant or
// partnership. Nothing is paid here; the owner writes back by email. A search that found nothing links here
// with ?q=, which fills in the request; an About panel's "Support this layer" adds ?support=<id>, which ticks it.
import { SUPPORT_COST } from '../../shared/requested-by.mjs';
import { layerIsNonCommercial } from '../../shared/licences.mjs';
import { LEVEL_META } from '../../shared/level-meta.mjs';

type Kind = 'new' | 'support' | 'grant';
type Fields = { what: string; place: string; source: string; name: string; email: string };
type CatalogLike = { layers: { id: string; level?: string; source?: string; licence?: string; non_commercial?: boolean;
  provenance?: string }[]; level_meta?: Record<string, { label?: string }> };

const MAX_Q = 200;

/** What a ?q= search fills in, and the layer a ?support= link ticks. */
export function prefill(search: string): { what: string; q: string; support: string } {
  const p = new URLSearchParams(search);
  const q = (p.get('q') || '').trim().slice(0, MAX_Q);
  const support = (p.get('support') || '').trim();
  return { what: q, q, support: /^[a-z0-9_]{1,80}$/.test(support) ? support : '' };
}

/** The layers that can be supported: open (never non-commercial) and curated (a community layer belongs to its
 *  author), supported already or not; by their title, with the source after a comma where layers share a title
 *  (States from LGD, Survey of India and Bhuvan). */
export function supportableLayers(catalog: CatalogLike): { id: string; label: string }[] {
  const meta = LEVEL_META as Record<string, { label?: string }>;
  const title = (l: CatalogLike['layers'][number]) => {
    const lvl = l.level || l.id;
    return catalog.level_meta?.[lvl]?.label || meta[lvl]?.label || l.id;
  };
  const shared = new Map<string, number>();
  for (const l of catalog.layers) shared.set(title(l), (shared.get(title(l)) || 0) + 1);
  return catalog.layers
    .filter((l) => l.provenance !== 'community' && !layerIsNonCommercial(l))
    .map((l) => ({ id: l.id, label: (shared.get(title(l)) || 0) > 1 && l.source ? `${title(l)}, ${l.source}` : title(l) }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

/** The running total under the layer list. */
export function supportTotal(n: number): string {
  if (!n) return 'Choose the layers to support';
  return `${n} ${n === 1 ? 'layer' : 'layers'} for a year: Rs ${(n * SUPPORT_COST).toLocaleString('en-IN')}`;
}

/** The JSON body /api/request-layer reads: only the fields the kind uses. */
export function requestBody(kind: Kind, f: Fields, layers: string[], q: string, token: string | null) {
  const who = { name: f.name.trim(), email: f.email.trim(), turnstile_token: token || '' };
  if (kind === 'support') return { kind, layers, ...who };
  if (kind === 'grant') return { kind, what: f.what.trim(), ...who };
  return { kind, what: f.what.trim(), place: f.place.trim(), source: f.source.trim(), ...who, q };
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
  const picks = form.querySelector<HTMLElement>('#rq-layers')!;
  const total = form.querySelector<HTMLElement>('#rq-total')!;
  const { what, q, support } = prefill(location.search);
  if (what && !field('what').value) field('what').value = what;
  const kind = (): Kind => (form.querySelector<HTMLInputElement>('input[name="kind"]:checked')?.value || 'new') as Kind;
  const ticked = () => [...picks.querySelectorAll<HTMLInputElement>('input:checked')].map((c) => c.value);
  const recount = () => { total.textContent = supportTotal(ticked().length); };

  // The layer list loads once, when Support is first chosen; a ?support= layer comes first, ticked.
  let listed = false;
  const fillPicks = async (pick = '') => {
    if (listed) return;
    listed = true;
    try {
      const cat = (await (await fetch('/catalog.json')).json()) as CatalogLike;
      const all = supportableLayers(cat);
      const first = all.filter((l) => l.id === pick);
      for (const l of [...first, ...all.filter((x) => x.id !== pick)]) {
        const label = document.createElement('label');
        const box = Object.assign(document.createElement('input'), { type: 'checkbox', value: l.id, checked: l.id === pick });
        label.appendChild(box);
        label.appendChild(document.createTextNode(` ${l.label}`));
        picks.appendChild(label);
      }
      recount();
    } catch {
      listed = false;
    }
  };
  picks.addEventListener('change', recount);
  field('find').addEventListener('input', () => {
    const t = field('find').value.trim().toLowerCase();
    picks.querySelectorAll<HTMLLabelElement>('label').forEach((l) => { l.hidden = !!t && !l.textContent!.toLowerCase().includes(t); });
  });

  // Only the chosen kind's fields show, and only they are required.
  const showKind = () => {
    const k = kind();
    form.querySelectorAll<HTMLElement>('[data-kind]').forEach((el) => { el.hidden = !el.dataset.kind!.split(' ').includes(k); });
    field('what').required = k === 'new';
    field('fund').required = k === 'grant';
    field('name').required = k === 'grant';
    if (k === 'support') void fillPicks();
  };
  form.querySelectorAll<HTMLInputElement>('input[name="kind"]').forEach((r) => r.addEventListener('change', showKind));
  if (support) {
    const k = form.querySelector<HTMLInputElement>('input[name="kind"][value="support"]');
    if (k) k.checked = true;
    void fillPicks(support);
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
    const k = kind();
    const f = { what: k === 'grant' ? field('fund').value : field('what').value, place: field('place').value,
      source: field('source').value, name: field('name').value, email: field('email').value };
    send.disabled = true;
    status.dataset.state = '';
    status.textContent = 'Sending…';
    let shown: { ok: boolean; text: string };
    try {
      const res = await fetch('/api/request-layer', { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify(requestBody(k, f, ticked(), q, token)) });
      shown = answerText(res.status, (await res.json().catch(() => ({}))) as Parameters<typeof answerText>[1]);
    } catch {
      shown = answerText(0, {});
    }
    status.dataset.state = shown.ok ? 'ok' : 'error';
    status.textContent = shown.text;
    send.disabled = false;
    if (shown.ok) {
      form.querySelectorAll<HTMLInputElement>(`input[name="kind"][value="${k}"]`).forEach((r) => { r.checked = true; });
      form.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>('textarea, input:not([type=radio])').forEach((el) => {
        if (el instanceof HTMLInputElement && el.type === 'checkbox') el.checked = false; else el.value = '';
      });
      picks.querySelectorAll('label').forEach((l) => { l.hidden = false; });
      recount();
      showKind();
    }
    // @ts-expect-error Cloudflare's global
    if (widget != null) window.turnstile?.reset(widget);
    token = null;
  });
}

if (typeof document !== 'undefined') wire();
