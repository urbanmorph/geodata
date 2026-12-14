// Solve a Turnstile token to send with create/contribute. Turnstile requires
// https, so on http/localhost (dev) we skip it — the server also skips
// verification when no secret is configured, so local testing stays clean and
// error-free. In prod (https) the invisible widget solves in the background.
import { TURNSTILE_SITEKEY } from './config';

interface TurnstileApi {
  render: (el: HTMLElement, opts: Record<string, unknown>) => string;
  execute: (el: HTMLElement | string) => void;
  remove: (id: string) => void;
}
declare global {
  interface Window { turnstile?: TurnstileApi; }
}

export function turnstileActive(): boolean {
  return typeof location !== 'undefined' && location.protocol === 'https:';
}

let loading: Promise<void> | null = null;
function load(): Promise<void> {
  if (window.turnstile) return Promise.resolve();
  if (loading) return loading;
  loading = new Promise<void>((resolve, reject) => {
    const s = document.createElement('script');
    s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
    s.async = true;
    s.onload = () => resolve();
    // Forget a failed load (e.g. offline), so the next send tries again.
    s.onerror = () => { loading = null; s.remove(); reject(new Error('turnstile load failed')); };
    document.head.appendChild(s);
  });
  return loading;
}

/** The longest a send waits for a token (script load and widget together). */
const TOKEN_WAIT_MS = 9000;

export async function turnstileToken(): Promise<string> {
  if (!turnstileActive()) return ''; // dev / http — server skips verification too
  // One clock from the start: a script that never loads (a blocker, a stalled
  // connection) gives up as surely as a widget that never answers.
  let timer: ReturnType<typeof setTimeout> | undefined;
  let over = false;
  const late = new Promise<''>((r) => { timer = setTimeout(() => { over = true; r(''); }, TOKEN_WAIT_MS); });
  try {
    // A script that arrives after time ran out renders no widget for this send.
    return await Promise.race([late, load().then(() => (over ? '' : solve(late)))]);
  } catch {
    return '';
  } finally {
    clearTimeout(timer);
  }
}

// The invisible widget, off-screen (not display:none: Turnstile rejects that),
// solved in the background via execute(); removed when it answers or time runs out.
function solve(late: Promise<''>): Promise<string> {
  const ts = window.turnstile!;
  return new Promise<string>((resolve) => {
    const el = document.createElement('div');
    el.style.position = 'fixed';
    el.style.left = '-9999px';
    el.style.bottom = '0';
    document.body.appendChild(el);
    let settled = false;
    let id = '';
    const done = (t: string) => {
      if (settled) return;
      settled = true;
      try { ts.remove(id); } catch { /* noop */ }
      el.remove();
      resolve(t);
    };
    void late.then(done);
    try {
      id = ts.render(el, {
        sitekey: TURNSTILE_SITEKEY,
        callback: (t: string) => done(t),
        'error-callback': () => done(''),
        'timeout-callback': () => done(''),
      });
      ts.execute(el);
    } catch {
      done('');
    }
  });
}
