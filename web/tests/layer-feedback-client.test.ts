// @vitest-environment happy-dom
// "Useful" and "Report a problem" in a layer's About panel, the report form over the map (with an optional
// pin), and the one-time question after a download (owner, 2026-12-05).
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import {
  problemsLine, feedbackHtml, wireFeedback, openReportForm, closeReportForm, askAfterDownload, problemBody, onPin, onReportOpen,
} from '../src/layer-feedback';

type Sent = { url: string; body: Record<string, unknown> | null; method: string };
let sent: Sent[];
let state: { useful: number; myVote: 0 | 1; problems_open: number };

function stubFetch() {
  sent = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(String(init.body)) : null;
    sent.push({ url, body, method: init?.method || 'GET' });
    if (body?.kind === 'useful') {
      state = { ...state, myVote: body.vote, useful: state.useful + (body.vote ? 1 : -1) };
      return new Response(JSON.stringify(state));
    }
    if (body?.kind === 'problem') {
      return new Response(JSON.stringify({ reference: 'req_abcdefghij', message: "Thanks. We'll look at it. If you left an email, we'll tell you what we find." }), { status: 201 });
    }
    return new Response(JSON.stringify(state));
  }));
}
const flush = () => new Promise((r) => setTimeout(r, 0));

/** The slice of a MapLibre map the form uses. */
function fakeMap() {
  const handlers = new Set<(e: { lngLat: { lat: number; lng: number } }) => void>();
  return {
    handlers,
    on: (_: string, h: (e: { lngLat: { lat: number; lng: number } }) => void) => { handlers.add(h); },
    off: (_: string, h: (e: { lngLat: { lat: number; lng: number } }) => void) => { handlers.delete(h); },
    getCenter: () => ({ lat: 12.971599, lng: 77.594566 }),
    tap(lat: number, lng: number) { for (const h of handlers) h({ lngLat: { lat, lng } }); },
  };
}
const layer = { id: 'wards_patna', title: 'Patna Wards' };

beforeEach(() => {
  document.body.innerHTML = '<div id="map" data-turnstile-sitekey="1x00000000000000000000AA"></div>';
  localStorage.clear();
  state = { useful: 14, myVote: 0, problems_open: 0 };
  stubFetch();
});
afterEach(() => { closeReportForm(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe('problemsLine', () => {
  it('says how many problems are open, and nothing when none is', () => {
    expect(problemsLine(0)).toBe('');
    expect(problemsLine(1)).toBe('1 problem reported and being looked at');
    expect(problemsLine(3)).toBe('3 problems reported and being looked at');
  });
});

describe('the About panel buttons', () => {
  const panel = () => {
    const el = document.createElement('div');
    el.innerHTML = feedbackHtml();
    document.body.appendChild(el);
    return el;
  };

  it('are a Useful toggle with its count and a Report a problem button, both 44px buttons', () => {
    const el = panel();
    const useful = el.querySelector<HTMLButtonElement>('[data-useful]')!;
    expect(useful.getAttribute('aria-pressed')).toBe('false');
    expect(useful.textContent).toContain('Useful');
    expect(el.querySelector('[data-report]')!.textContent).toBe('Report a problem');
    expect(el.querySelectorAll('button.btn').length).toBe(2);
  });

  it('fill in the count, this person\'s vote and the open problems', async () => {
    state = { useful: 14, myVote: 1, problems_open: 1 };
    const el = panel();
    await wireFeedback(el, layer, () => null);
    expect(sent[0].url).toBe('/api/layer-feedback/wards_patna');
    expect(el.querySelector('[data-useful-count]')!.textContent).toBe('14');
    expect(el.querySelector('[data-useful]')!.getAttribute('aria-pressed')).toBe('true');
    const p = el.querySelector<HTMLElement>('[data-problems]')!;
    expect([p.hidden, p.textContent]).toEqual([false, '1 problem reported and being looked at']);
  });

  it('shows no count until the first vote (a bare "Useful", not "Useful 0")', async () => {
    state = { useful: 0, myVote: 0, problems_open: 0 };
    const el = panel();
    await wireFeedback(el, layer, () => null);
    expect(el.querySelector('[data-useful-count]')!.textContent).toBe('');
  });

  it('toggles the vote and keeps the count the server sends', async () => {
    const el = panel();
    await wireFeedback(el, layer, () => null);
    const useful = el.querySelector<HTMLButtonElement>('[data-useful]')!;
    useful.click();
    await flush(); await flush();
    expect(sent.at(-1)!.body).toEqual({ kind: 'useful', vote: 1 });
    expect([useful.getAttribute('aria-pressed'), el.querySelector('[data-useful-count]')!.textContent]).toEqual(['true', '15']);
    useful.click();
    await flush(); await flush();
    expect(sent.at(-1)!.body).toEqual({ kind: 'useful', vote: 0 });
    expect(useful.getAttribute('aria-pressed')).toBe('false');
  });

  it('opens the report form from Report a problem', async () => {
    const el = panel();
    await wireFeedback(el, layer, () => null);
    el.querySelector<HTMLButtonElement>('[data-report]')!.click();
    expect(document.querySelector('.report-form')).not.toBeNull();
  });
});

describe('the report form', () => {
  it('asks what is wrong (required, up to 2000), an optional pin and an optional email, and names the layer', () => {
    openReportForm(layer, () => null);
    const form = document.querySelector<HTMLFormElement>('.report-form')!;
    expect(form.getAttribute('aria-labelledby')).toBeTruthy();
    expect(form.textContent).toContain('Patna Wards');
    const what = form.querySelector<HTMLTextAreaElement>('textarea[name="what"]')!;
    expect([what.required, what.maxLength]).toEqual([true, 2000]);
    expect(form.textContent).toContain('For our reply. Never shown, and deleted after 12 months');
    expect(form.querySelector<HTMLInputElement>('input[name="email"]')!.required).toBe(false);
    expect(form.textContent).toContain('Tap the map to place a pin');
    expect(document.activeElement).toBe(what);
  });

  it('places the pin where the map is tapped, or at the map centre, and can take it away', () => {
    const drawn: unknown[] = [];
    onPin((p) => drawn.push(p));
    const map = fakeMap();
    openReportForm(layer, () => map as never);
    const pin = () => document.querySelector('[data-pin-status]')!.textContent;
    expect(pin()).toBe('No pin');
    map.tap(25.6123456, 85.1376543);
    expect(pin()).toBe('Pin at 25.61235, 85.13765');
    document.querySelector<HTMLButtonElement>('[data-pin-centre]')!.click();
    expect(pin()).toBe('Pin at 12.97160, 77.59457');
    document.querySelector<HTMLButtonElement>('[data-pin-clear]')!.click();
    expect(pin()).toBe('No pin');
    // the map shows each pin, and none once it is taken away or the form closes
    expect(drawn).toEqual([{ lat: 25.6123456, lng: 85.1376543 }, { lat: 12.971599, lng: 77.594566 }, null]);
    map.tap(1, 2);
    closeReportForm();
    expect(drawn.at(-1)).toBeNull();
    onPin(() => {});
  });

  it('lets the map clear the way first (a phone sheet\'s scrim would take the taps meant for the pin)', () => {
    const ran: string[] = [];
    onReportOpen(() => ran.push(document.querySelector('.report-form') ? 'after' : 'before'));
    openReportForm(layer, () => null);
    expect(ran).toEqual(['before']);
    onReportOpen(() => {});
  });

  it('stops listening to the map once closed', () => {
    const map = fakeMap();
    openReportForm(layer, () => map as never);
    expect(map.handlers.size).toBe(1);
    expect(closeReportForm()).toBe(true);
    expect(map.handlers.size).toBe(0);
    expect(document.querySelector('.report-form')).toBeNull();
    expect(closeReportForm()).toBe(false);
  });

  it('closes on Escape', () => {
    openReportForm(layer, () => null);
    document.querySelector('.report-form')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(document.querySelector('.report-form')).toBeNull();
  });

  it('waits for the verification check before sending', async () => {
    openReportForm(layer, () => null);
    const form = document.querySelector<HTMLFormElement>('.report-form')!;
    form.querySelector<HTMLTextAreaElement>('textarea')!.value = 'Ward 59 is wrong';
    form.dispatchEvent(new Event('submit', { cancelable: true }));
    await flush();
    expect(sent.filter((s) => s.method === 'POST')).toEqual([]);
    expect(form.querySelector('[data-report-status]')!.textContent).toMatch(/verification check/);
  });

  it('sends the report with the pin and the token, then thanks the sender', async () => {
    const map = fakeMap();
    openReportForm(layer, () => map as never, { token: () => 'tok', reset: () => {} });
    const form = document.querySelector<HTMLFormElement>('.report-form')!;
    form.querySelector<HTMLTextAreaElement>('textarea')!.value = ' Ward 59 boundary cuts through the old city ';
    form.querySelector<HTMLInputElement>('input[name="email"]')!.value = 'person@example.org';
    map.tap(25.61, 85.14);
    form.dispatchEvent(new Event('submit', { cancelable: true }));
    await flush(); await flush();
    const post = sent.find((s) => s.method === 'POST')!;
    expect(post.url).toBe('/api/layer-feedback/wards_patna');
    expect(post.body).toEqual({ kind: 'problem', what: 'Ward 59 boundary cuts through the old city', email: 'person@example.org',
      lat: 25.61, lng: 85.14, turnstile_token: 'tok' });
    expect(document.querySelector('[data-report-status]')!.textContent)
      .toBe("Thanks. We'll look at it. If you left an email, we'll tell you what we find.");
  });
});

describe('problemBody', () => {
  it('sends no pin when none is placed, and rounds a pin to about a metre', () => {
    expect(problemBody(' x ', ' ', null, 't')).toEqual({ kind: 'problem', what: 'x', email: '', lat: null, lng: null, turnstile_token: 't' });
    expect(problemBody('x', '', { lat: 25.123456789, lng: 85.987654321 }, 't')).toMatchObject({ lat: 25.12346, lng: 85.98765 });
  });
});

describe('the question after a download', () => {
  // the page remembers what it asked (as well as localStorage), so each test asks about its own layer
  const layer2 = { id: 'wards_pune', title: 'Pune Wards' };
  it('asks once per layer, as a status message with two 44px answers', () => {
    expect(askAfterDownload(layer, () => null)).toBe(true);
    const toast = document.querySelector<HTMLElement>('.fb-toast')!;
    expect(toast.getAttribute('role')).toBe('status');
    expect(toast.textContent).toContain('Downloading Patna Wards. Was this layer useful?');
    expect([...toast.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Yes', "Something's wrong", 'Close']);
    toast.querySelector<HTMLButtonElement>('[data-close]')!.click();
    expect(document.querySelector('.fb-toast')).toBeNull();
    // never again for this layer, even after a reload
    expect(askAfterDownload(layer, () => null)).toBe(false);
    expect(document.querySelector('.fb-toast')).toBeNull();
    expect(askAfterDownload({ id: 'lgd_states', title: 'States' }, () => null)).toBe(true);
  });

  it('Yes records a useful vote and says thanks', async () => {
    askAfterDownload(layer2, () => null);
    document.querySelector<HTMLButtonElement>('.fb-toast [data-yes]')!.click();
    await flush(); await flush();
    expect(sent.at(-1)).toMatchObject({ url: '/api/layer-feedback/wards_pune', body: { kind: 'useful', vote: 1 } });
    expect(document.querySelector('.fb-toast')!.textContent).toContain('Thanks');
  });

  it('leaves soon after Yes, even when the answered button had focus', async () => {
    vi.useFakeTimers();
    askAfterDownload({ id: 'wards_agra', title: 'Agra Wards' }, () => null);
    const toast = document.querySelector<HTMLElement>('.fb-toast')!;
    toast.dispatchEvent(new Event('focusin'));
    toast.querySelector<HTMLButtonElement>('[data-yes]')!.click();
    toast.dispatchEvent(new Event('focusout'));   // the button that had focus is gone
    vi.advanceTimersByTime(3000);
    expect(document.querySelector('.fb-toast')).toBeNull();
  });

  it('Yes shows in the About panel straight away', async () => {
    const el = document.createElement('div');
    el.innerHTML = feedbackHtml();
    document.body.appendChild(el);
    await wireFeedback(el, { id: 'wards_kota', title: 'Kota Wards' }, () => null);
    askAfterDownload({ id: 'wards_kota', title: 'Kota Wards' }, () => null);
    document.querySelector<HTMLButtonElement>('.fb-toast [data-yes]')!.click();
    await flush(); await flush(); await flush();
    expect(el.querySelector('[data-useful]')!.getAttribute('aria-pressed')).toBe('true');
    expect(el.querySelector('[data-useful-count]')!.textContent).toBe('15');
  });

  it("Something's wrong opens the report form", () => {
    askAfterDownload({ id: 'wards_delhi', title: 'Delhi Wards' }, () => null);
    document.querySelector<HTMLButtonElement>('.fb-toast [data-wrong]')!.click();
    expect(document.querySelector('.fb-toast')).toBeNull();
    expect(document.querySelector('.report-form')).not.toBeNull();
  });

  it('goes away on its own, but not while someone is using it', () => {
    vi.useFakeTimers();
    askAfterDownload({ id: 'wards_surat', title: 'Surat Wards' }, () => null);
    const toast = document.querySelector<HTMLElement>('.fb-toast')!;
    toast.dispatchEvent(new Event('focusin'));
    vi.advanceTimersByTime(30_000);
    expect(document.querySelector('.fb-toast')).not.toBeNull();
    toast.dispatchEvent(new Event('focusout'));
    vi.advanceTimersByTime(15_000);
    expect(document.querySelector('.fb-toast')).toBeNull();
  });

  it('still asks when the browser keeps no storage (private mode), just not again on this page', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('denied'); });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('denied'); });
    expect(askAfterDownload({ id: 'private_one', title: 'P' }, () => null)).toBe(true);
    document.querySelector<HTMLButtonElement>('.fb-toast [data-close]')!.click();
    expect(askAfterDownload({ id: 'private_one', title: 'P' }, () => null)).toBe(false);
    vi.restoreAllMocks();
  });
});

describe('a problem report on a stalled connection', () => {
  it('gives up after 15 s with the timeout message, and the send button comes back', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', vi.fn((_u: string, init: RequestInit = {}) =>
      new Promise((_ok, fail) => init.signal?.addEventListener('abort', () => fail(init.signal!.reason), { once: true }))));
    openReportForm(layer, () => null, { token: () => 'tok', reset: () => {} });
    const form = document.querySelector<HTMLFormElement>('.report-form')!;
    form.querySelector<HTMLTextAreaElement>('textarea')!.value = 'Ward 59 boundary is wrong';
    form.dispatchEvent(new Event('submit', { cancelable: true }));
    await vi.advanceTimersByTimeAsync(15000);
    expect(document.querySelector('[data-report-status]')!.textContent)
      .toBe('This is taking too long. Check your connection and try again.');
    expect(form.querySelector<HTMLButtonElement>('button[type="submit"]')!.disabled).toBe(false);
  });
});
