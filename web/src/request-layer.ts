// The one form on /take-part: posts to /api/request-layer. Three kinds, one card each: request a new layer
// (free), support layers (from Rs 1,000 a layer for a year, any number of supporters per layer), or a grant or
// partnership. Nothing is paid here; the owner writes back by email. The chosen card is aria-pressed, the URL
// hash names it (take-part-hash.ts) and the name and email fields say what they are for. A search that found
// nothing links here with ?q=, which fills in the request; an About panel's "Support it" adds
// ?support=<id>, which opens Support with that layer ticked.
import { SUPPORT_COST } from '../../shared/requested-by.mjs';
import { layerIsNonCommercial } from '../../shared/licences.mjs';
import { LEVEL_META } from '../../shared/level-meta.mjs';
import { cameFromSearch } from '../../shared/came-from';
import { lazyTurnstile, notReady } from './turnstile-lazy';
import { KIND_HASH, kindOfHash, type Kind } from './take-part-hash';
import { getCatalog } from './catalog';
import { fetchWithTimeout, isTimeout, TIMEOUT_MESSAGE } from './util';

type Fields = { what: string; place: string; source: string; use: string; name: string; email: string };
type CatalogLike = { layers?: { id: string; level?: string | null; source?: string; licence?: string; non_commercial?: boolean;
  provenance?: string }[]; level_meta?: Record<string, { label?: string }> };

const MAX_Q = 200;

/** What a ?q= search fills in, and the layer a ?support= link ticks. */
export function prefill(search: string): { what: string; q: string; support: string } {
  const p = new URLSearchParams(search);
  const q = (p.get('q') || '').trim().slice(0, MAX_Q);
  const support = (p.get('support') || '').trim();
  return { what: q, q, support: /^[a-z0-9_]{1,80}$/.test(support) ? support : '' };
}

/** The card a page opens on: Support for a ?support= link, else the one the hash names, else Request. */
export function kindFromLocation(search: string, hash: string): Kind {
  return prefill(search).support ? 'support' : kindOfHash(hash) ?? 'new';
}

/** The hash a card writes into the URL. */
export const hashFor = (k: Kind): string => KIND_HASH[k];

/** What the name field, the email hint and the send button say for each kind. The server's answer says the rest. */
const COPY: Record<Kind, { nameLabel: string; nameHint: string; emailHint: string; send: string }> = {
  new: {
    nameLabel: 'Credit on the layer',
    nameHint: 'Your name, organisation or a handle, as it should appear once the layer is published. Type anonymous if you’d rather not be named.',
    emailHint: 'For our reply. Never shown, and deleted 12 months after you send this.',
    send: 'Send request',
  },
  support: {
    nameLabel: 'Credit on the layers',
    nameHint: 'Your name, organisation or a handle, shown on each layer you pick for a year. Type anonymous if you’d rather not be named.',
    emailHint: 'We’ll reply with the UPI details. Never shown, and deleted after 12 months.',
    send: 'Send',
  },
  grant: {
    nameLabel: 'Organisation',
    nameHint: '',
    emailHint: 'For our reply. Never shown, and deleted after 12 months.',
    send: 'Send',
  },
};
export const kindCopy = (k: Kind) => COPY[k];

/** The fields a kind can't be sent without, as /api/request-layer checks them: a credit (a name, handle or
 *  "anonymous") and an email always, plus what is needed (a request) or what to fund (a grant). */
const REQUIRED: Record<Kind, readonly string[]> = { new: ['what', 'name', 'email'], support: ['name', 'email'], grant: ['fund', 'name', 'email'] };
export const requiredFields = (k: Kind): readonly string[] => REQUIRED[k];

/** The layers that can be supported: open (never non-commercial) and curated (a community layer belongs to its
 *  author), supported already or not; by their title, with the source after a comma where layers share a title
 *  (States from LGD, Survey of India and Bhuvan). */
export function supportableLayers(catalog: CatalogLike): { id: string; label: string }[] {
  const meta = LEVEL_META as Record<string, { label?: string }>;
  const layers = catalog.layers ?? [];
  const title = (l: (typeof layers)[number]) => {
    const lvl = l.level || l.id;
    return catalog.level_meta?.[lvl]?.label || meta[lvl]?.label || l.id;
  };
  const shared = new Map<string, number>();
  for (const l of layers) shared.set(title(l), (shared.get(title(l)) || 0) + 1);
  return layers
    .filter((l) => l.provenance !== 'community' && !layerIsNonCommercial(l))
    .map((l) => ({ id: l.id, label: (shared.get(title(l)) || 0) > 1 && l.source ? `${title(l)}, ${l.source}` : title(l) }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

/** The running total under the layer list. */
export function supportTotal(n: number): string {
  if (!n) return 'Choose the layers to support';
  return `${n} ${n === 1 ? 'layer' : 'layers'} for a year: from Rs ${(n * SUPPORT_COST).toLocaleString('en-IN')}`;
}

/** The JSON body /api/request-layer reads: only the fields the kind uses. */
export function requestBody(kind: Kind, f: Fields, layers: string[], q: string, token: string | null) {
  const who = { name: f.name.trim(), email: f.email.trim(), turnstile_token: token || '' };
  if (kind === 'support') return { kind, layers, ...who };
  if (kind === 'grant') return { kind, what: f.what.trim(), ...who };
  return { kind, what: f.what.trim(), place: f.place.trim(), source: f.source.trim(), use: f.use.trim(), ...who, q };
}

const sentence = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1).replace(/\.?$/, '.') : s);

/** The server's answer as one message for the page. */
export function answerText(status: number, body: { reference?: string; message?: string; error?: string }) {
  if (status === 201 && body.reference) return { ok: true, text: `${body.message || 'Request received.'} Your reference: ${body.reference}` };
  if (body.error) return { ok: false, text: sentence(body.error) };
  return { ok: false, text: "We couldn't send your request. Please try again." };
}

export { notReady };

/** Fills the Support card's layer list (the ?support= layer first, ticked); false, with a message in the list,
 *  when the layers could not be loaded. */
export async function fillLayerPicks(picks: HTMLElement, pick: string, load: () => Promise<CatalogLike>): Promise<boolean> {
  let all: { id: string; label: string }[];
  try {
    all = supportableLayers(await load());
  } catch {
    picks.replaceChildren(Object.assign(document.createElement('p'), {
      className: 'rq-picks-error', textContent: "Couldn't load the layer list. Try again.",
    }));
    picks.lastElementChild!.setAttribute('role', 'alert');
    return false;
  }
  picks.replaceChildren();
  const first = all.filter((l) => l.id === pick);
  for (const l of [...first, ...all.filter((x) => x.id !== pick)]) {
    const label = document.createElement('label');
    label.appendChild(Object.assign(document.createElement('input'), { type: 'checkbox', value: l.id, checked: l.id === pick }));
    label.appendChild(document.createTextNode(` ${l.label}`));
    picks.appendChild(label);
  }
  return true;
}

/** Wires the cards and the form on /take-part (take-part.ts calls it). */
export function wireRequestForm(): void {
  const panel = document.querySelector<HTMLElement>('#tp-panel');
  const form = document.querySelector<HTMLFormElement>('#request-form');
  if (!panel || !form) return;
  const cards = [...document.querySelectorAll<HTMLButtonElement>('button.tp-card[data-kind]')];
  const status = form.querySelector<HTMLElement>('#rq-status')!;
  const send = form.querySelector<HTMLButtonElement>('#rq-send')!;
  const captcha = form.querySelector<HTMLElement>('#rq-captcha')!;
  const field = (id: string) => form.querySelector<HTMLInputElement | HTMLTextAreaElement>(`#rq-${id}`)!;
  const text = (id: string) => form.querySelector<HTMLElement>(`#rq-${id}`)!;
  const picks = form.querySelector<HTMLElement>('#rq-layers')!;
  const total = form.querySelector<HTMLElement>('#rq-total')!;
  const { what, q, support } = prefill(location.search);
  if (what && !field('what').value) field('what').value = what;
  let kind: Kind = kindFromLocation(location.search, location.hash);
  const ticked = () => [...picks.querySelectorAll<HTMLInputElement>('input:checked')].map((c) => c.value);
  const recount = () => { total.textContent = supportTotal(ticked().length); };

  // The layer list loads once, when Support is first chosen; a ?support= layer comes first, ticked.
  let listed = false;
  const fillPicks = async (pick = '') => {
    if (listed) return;
    listed = true;
    listed = await fillLayerPicks(picks, pick, getCatalog);   // false: the next choice of Support tries again
    recount();
  };
  picks.addEventListener('change', recount);
  field('find').addEventListener('input', () => {
    const t = field('find').value.trim().toLowerCase();
    picks.querySelectorAll<HTMLLabelElement>('label').forEach((l) => { l.hidden = !!t && !l.textContent!.toLowerCase().includes(t); });
  });

  // The chosen card is pressed; only its explanation and fields show, only they are required (and marked so),
  // and the name and email fields say what they are for.
  const show = (k: Kind) => {
    kind = k;
    for (const c of cards) c.setAttribute('aria-pressed', String(c.dataset.kind === k));
    panel.querySelectorAll<HTMLElement>('[data-kind]').forEach((el) => { el.hidden = !el.dataset.kind!.split(' ').includes(k); });
    for (const id of ['what', 'fund', 'name', 'email']) {
      const need = requiredFields(k).includes(id);
      field(id).required = need;
      text(`${id}-need`).hidden = !need;
    }
    const copy = kindCopy(k);
    text('name-label').textContent = copy.nameLabel;
    text('name-hint').textContent = copy.nameHint;
    text('name-hint').hidden = !copy.nameHint;
    text('email-hint').textContent = copy.emailHint;
    send.textContent = copy.send;
    if (k === 'support') void fillPicks();
  };
  // A card click keeps the page where it is, writes the hash (so the link can be shared) and, when the form is
  // below the screen (phones: the cards stack), brings it into view.
  for (const c of cards) {
    c.addEventListener('click', () => {
      const k = c.dataset.kind as Kind;
      show(k);
      history.replaceState(null, '', location.pathname + location.search + hashFor(k));
      if (panel.getBoundingClientRect().top > innerHeight * 0.75) {
        panel.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
      }
    });
  }
  // A footer link on this page (/take-part#support) switches the card too.
  window.addEventListener('hashchange', () => { const k = kindOfHash(location.hash); if (k) show(k); });
  if (support) void fillPicks(support);
  show(kind);

  const turnstile = lazyTurnstile(captcha, captcha.dataset.sitekey ?? '');
  form.addEventListener('focusin', turnstile.load);

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    // A required field left empty: the browser points at it, before the check or the server is asked.
    if (!form.reportValidity()) return;
    const token = turnstile.token();
    const wait = notReady(token);
    if (wait) {
      status.dataset.state = 'error';
      status.textContent = wait;
      return;
    }
    const k = kind;
    const f = { what: k === 'grant' ? field('fund').value : field('what').value, place: field('place').value,
      source: field('source').value, use: field('use').value, name: field('name').value, email: field('email').value };
    send.disabled = true;
    status.dataset.state = '';
    status.textContent = 'Sending…';
    let shown: { ok: boolean; text: string };
    try {
      const res = await fetchWithTimeout('/api/request-layer', { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ ...requestBody(k, f, ticked(), q, token), came_from: cameFromSearch(location.search) }) });
      shown = answerText(res.status, (await res.json().catch(() => ({}))) as Parameters<typeof answerText>[1]);
    } catch (e) {
      shown = isTimeout(e) ? { ok: false, text: TIMEOUT_MESSAGE } : answerText(0, {});
    }
    status.dataset.state = shown.ok ? 'ok' : 'error';
    status.textContent = shown.text;
    send.disabled = false;
    if (shown.ok) {
      form.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>('textarea, input').forEach((el) => {
        if (el instanceof HTMLInputElement && el.type === 'checkbox') el.checked = false; else el.value = '';
      });
      picks.querySelectorAll('label').forEach((l) => { l.hidden = false; });
      recount();
    }
    turnstile.reset();
  });
}
