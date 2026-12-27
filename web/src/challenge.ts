// /challenge: one file with many parts (data-page), and the address after # says which part shows (#plan, #build/tools).
// Three forms post to /api/challenge: the problem form (one question at a time), the solution form, and the note on
// each problem's page. shared/challenge.ts holds the rules, and the server checks the same ones.
import { check, NEEDS, NOTHING_YET, MADE, TEAMS, type Kind } from '../../shared/challenge';
import { lazyTurnstile, notReady } from './turnstile-lazy';
import { submitKeyHolder } from './submit-key';
import { fetchWithTimeout, isTimeout, TIMEOUT_MESSAGE } from './util';
import { wireCopyButtons } from './mcp-page';

const LISTS = ['have', 'used'];
const TICK = 'yes';

/** A form's answers as /api/challenge reads them: lists as lists, a single tick box as true or false. */
export function answers(form: HTMLFormElement): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const el of form.querySelectorAll<HTMLElement>('[name]') as unknown as Iterable<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) {
    const box = el instanceof HTMLInputElement && (el.type === 'checkbox' || el.type === 'radio') ? el : null;
    if (LISTS.includes(el.name)) { const list = (out[el.name] ??= []) as string[]; if (box?.checked) list.push(el.value); }
    else if (box?.type === 'checkbox' && el.value === TICK) out[el.name] = box.checked;
    else if (box) out[el.name] = box.checked ? el.value : out[el.name] ?? '';
    else if (!el.name.startsWith('cf-')) out[el.name] = el.value;   // Turnstile adds a hidden field of its own
  }
  return out;
}

/** The part of the page an address names, and the place in it (#build/tools: the part "build", at its "tools"). */
export function pageOf(hash: string, pages: string[]): { page: string; at: string } {
  const want = decodeURIComponent(hash.replace(/^#/, ''));
  if (pages.includes(want)) return { page: want, at: '' };
  const [first, at = ''] = want.split('/');
  if (first === 'problem') return { page: 'problems', at: '' };   // a problem that is no longer on the list
  return pages.includes(first) ? { page: first, at } : { page: 'home', at: '' };
}

/** The question each field of the problem form belongs to, counted from 0. */
const STEP: Record<string, number> = { need: 0, tell: 1, place: 2, state: 2, have: 3, name: 4, contact: 4, ok: 4, list: 4 };

/** Send a form. Its button waits, its message shows what went wrong, and `done` gets the reference. */
function wireSend(form: HTMLFormElement, kind: Kind, done: (reference: string) => void) {
  const err = form.querySelector<HTMLElement>('.err')!;
  const button = form.querySelector<HTMLButtonElement>('button[type=submit]')!;
  const box = form.querySelector<HTMLElement>('.captcha')!;
  const captcha = lazyTurnstile(box, box.dataset.sitekey ?? '');
  const key = submitKeyHolder();
  form.addEventListener('focusin', captcha.load);
  form.addEventListener('input', () => { err.textContent = ''; });
  const body = () => ({ kind, client_key: key.current(), ...answers(form) });
  /** Show what is wrong, and go to the field. */
  const fail = (message: string, field?: string) => {
    err.textContent = message;
    if (field) form.querySelector<HTMLElement>(`[name="${field}"]`)?.focus();
  };
  const send = async () => {
    const c = check(body());
    if (!c.ok) return fail(c.error, c.field);
    const wait = notReady(captcha.token());
    if (wait) { captcha.load(); return fail(wait); }
    const label = button.textContent;
    const off = [...form.querySelectorAll('button')];
    off.forEach((b) => { b.disabled = true; });
    button.textContent = 'Sending…';
    try {
      const res = await fetchWithTimeout('/api/challenge', { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ ...body(), turnstile_token: captcha.token() }) });
      const got = (await res.json().catch(() => ({}))) as { reference?: string; error?: string; field?: string };
      if (res.status === 201 && got.reference) { form.reset(); key.forget(); done(got.reference); }
      else fail(got.error || 'We could not send this. Please try again.', got.field);
    } catch (e) {
      fail(isTimeout(e) ? TIMEOUT_MESSAGE : 'We could not send this. Check your connection and try again.');
    } finally {
      off.forEach((b) => { b.disabled = false; });
      if (button.textContent === 'Sending…') button.textContent = label;
      captcha.reset();
    }
  };
  return { body, fail, send };
}

const el = <K extends keyof HTMLElementTagNameMap>(tag: K, text: string) => Object.assign(document.createElement(tag), { textContent: text });

/** The problem form: five questions, then a check of the answers, then the thank you. Returns a jump to a question. */
function wireProblem(form: HTMLFormElement): (need: string) => void {
  const steps = [...form.querySelectorAll<HTMLElement>('[data-step]')];
  const CHECK = steps.length;
  const $ = (id: string) => document.getElementById(`ch-${id}`)!;
  const back = $('back') as HTMLButtonElement, next = $('next') as HTMLButtonElement;
  const examples = [...document.querySelectorAll<HTMLButtonElement>('button[data-need]')];
  const wordsOf = (b: HTMLElement) => b.querySelector('b')!.textContent!;
  let at = 0;
  const { body, fail, send } = wireSend(form, 'problem', (reference) => { $('ref').textContent = reference; show(CHECK + 1); });
  const need = () => NEEDS[Number(answers(form).need || NEEDS.length - 1)];

  function show(n: number, move = true) {
    at = n;
    form.querySelector('.err')!.textContent = '';
    steps.forEach((s, i) => { s.hidden = i !== n; });
    $('check').hidden = n !== CHECK;
    $('done').hidden = n <= CHECK;
    $('progress').hidden = n >= CHECK;
    form.querySelector<HTMLElement>('.captcha')!.hidden = n !== CHECK;
    $('count').textContent = `Question ${n + 1} of ${CHECK}`;
    form.querySelectorAll('.bar li').forEach((l, i) => l.classList.toggle('on', i <= n));
    back.hidden = n === 0 || n > CHECK;
    next.textContent = n > CHECK ? 'Send another problem' : n === CHECK ? 'Send' : n === CHECK - 1 ? 'Check my answers' : 'Next';
    if (n === 1) {
      $('tell-title').textContent = need()[1] ? 'Tell us more' : 'Describe your problem';
      $('tell-help').textContent = need()[2];
    }
    if (n === CHECK) {
      const a = answers(form) as Record<string, string>;
      const some = (...xs: string[]) => xs.map((x) => x.trim()).filter(Boolean);
      $('summary').replaceChildren(...[
        ['What you need', need()[0]], ['In your words', a.tell.trim() || 'You did not write anything here.'], ['Where', some(a.place, a.state).join(', ')],
        ['What you have', (a.have as unknown as string[]).join('\n')], ['How we reach you', some(a.name, a.org, a.contact).join('\n')],
      ].map(([k, v]) => { const d = document.createElement('div'); d.appendChild(el('dt', k)); d.appendChild(el('dd', v)); return d; }));
    }
    if (!move) return;
    form.querySelector<HTMLElement>('fieldset:not([hidden]) legend, section:not([hidden]) h2')?.focus({ preventScroll: true });
    const { top } = form.getBoundingClientRect();
    if (top < 0 || top > innerHeight * 0.6) form.scrollIntoView({ block: 'start' });
  }

  // "Nothing yet" and the others cannot both be true.
  form.addEventListener('change', ({ target }) => {
    const box = target as HTMLInputElement;
    if (box.name !== 'have' || !box.checked) return;
    for (const other of form.querySelectorAll<HTMLInputElement>('[name=have]')) {
      if ((box.value === NOTHING_YET) !== (other.value === NOTHING_YET)) other.checked = false;
    }
  });
  back.addEventListener('click', () => show(at - 1));
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    if (at > CHECK) return show(0);
    if (at === CHECK) return void send();
    const c = check(body());
    if (!c.ok && (STEP[c.field] ?? CHECK) <= at) {
      if (STEP[c.field] < at) show(STEP[c.field]);
      return fail(c.error, c.field);
    }
    show(at + 1);
  });
  for (const b of examples) {
    b.addEventListener('click', () => {
      start(b.dataset.need!);
      const tell = form.querySelector<HTMLTextAreaElement>('[name=tell]')!;   // never write over the person's own words
      if (!tell.value.trim() || examples.some((x) => wordsOf(x) === tell.value)) tell.value = wordsOf(b);
      show(1);
    });
  }
  const start = (n: string) => {
    const pick = form.querySelector<HTMLInputElement>(`[name=need][value="${n}"]`);
    if (pick) pick.checked = true;
  };
  show(0, false);
  return (n) => { start(n); show(1, false); };
}

/** The other two forms show a thank you in their place, with a button to send another. */
function wireOnce(form: HTMLFormElement, kind: Kind, thanks: (sent: Record<string, unknown>) => string) {
  let sent: Record<string, unknown> = {};
  const { send } = wireSend(form, kind, (reference) => {
    const box = Object.assign(document.createElement('div'), { className: 'panel', tabIndex: -1 });
    box.setAttribute('role', 'status');
    for (const part of [el('h2', 'Thank you'), el('p', thanks(sent)), el('p', `Your reference is ${reference}. Please keep it.`)]) box.appendChild(part);
    const again = Object.assign(el('button', 'Send another'), { type: 'button', className: 'btn btn--line' });
    again.addEventListener('click', () => {
      box.remove();
      form.hidden = false;
      form.querySelector<HTMLElement>('select, input:not([type=hidden])')?.focus();
    });
    box.appendChild(again);
    form.parentNode!.insertBefore(box, form);
    form.hidden = true;
    box.focus({ preventScroll: true });
    box.scrollIntoView({ block: 'center' });
  });
  form.addEventListener('submit', (e) => { e.preventDefault(); sent = answers(form); void send(); });
}

export function start(): void {
  const pages = [...document.querySelectorAll<HTMLElement>('[data-page]')];
  const names = pages.map((p) => p.dataset.page!);
  const title = document.title;
  const jump = wireProblem(document.querySelector<HTMLFormElement>('form[data-form=problem]')!);
  const share = document.querySelector<HTMLFormElement>('form[data-form=solution]')!;
  wireOnce(share, 'solution', (a) => `We read it and check the links and the licences. If we can add it, it goes to ${a.made === MADE[0] ? TEAMS[0] : TEAMS[1]}, with your name on it. We will write to you.`);
  document.querySelectorAll<HTMLFormElement>('form[data-form=note]').forEach((f) => wireOnce(f, 'note',
    (a) => (a.about === 'working' ? 'We will add you to the count, and ask the people who sent the problem if they can share their data with you.' : 'We will send your question to the people who sent the problem, and put the answer on this page.')));

  for (const block of document.querySelectorAll<HTMLElement>('main .prompt, main pre')) {
    const b = Object.assign(el('button', 'Copy'), { type: 'button', className: 'btn btn--line copy' });
    b.dataset.copy = block.textContent!.trim();
    block.parentNode!.insertBefore(b, block.nextSibling);
  }
  wireCopyButtons(document);

  // The browser picks the wide or the upright video by itself, but not its cover.
  const video = document.querySelector('video')!;
  if (matchMedia('(max-width: 640px)').matches) video.poster = video.dataset.upright!;
  video.addEventListener('contextmenu', (e) => e.preventDefault());   // no "Save video as" (owner, 2026-12-27)

  let last = '';
  const route = (first = false) => {
    const { page, at } = pageOf(location.hash, names);
    pages.forEach((p) => { p.hidden = p.dataset.page !== page; });
    const now = pages[names.indexOf(page)], h1 = now.querySelector<HTMLElement>('h1')!;
    if (page !== 'home') video.pause();
    document.title = page === 'home' ? title : `${h1.textContent} · bharatlas`;
    if (last.startsWith('problem/') && page === 'share') {   // "Send a solution" on a problem's page answers that problem
      const pick = share.querySelector('[name=problem]') as HTMLSelectElement | null;
      if (pick) pick.value = last.slice('problem/'.length);
    }
    if (page === 'send' && /^\d$/.test(at)) jump(at);
    const tab = page.startsWith('problem/') || page === 'send' ? 'problems' : page === 'share' ? 'solutions' : page;
    document.querySelectorAll<HTMLAnchorElement>('.tabs a').forEach((a) => (a.hash === `#${tab}` ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
    last = page;
    const spot = at ? document.getElementById(`${page}-${at}`) : null;
    if (spot) { const box = spot.closest('details'); if (box) box.open = true; spot.tabIndex = -1; spot.focus({ preventScroll: true }); spot.scrollIntoView(); }
    else if (!first) { h1.focus({ preventScroll: true }); scrollTo(0, 0); }
  };
  addEventListener('hashchange', () => { if (location.hash !== '#main') route(); });
  // The same link a second time changes no address, so there is no hashchange.
  document.querySelector('main')!.addEventListener('click', (e) => {
    const a = (e.target as Element).closest<HTMLAnchorElement>('a[href^="#"]');
    if (a && a.hash === location.hash) route();
  });
  route(true);
}

if (typeof document !== 'undefined' && document.querySelector('[data-page]')) start();
