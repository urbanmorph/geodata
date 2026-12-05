// Cloudflare Turnstile, loaded only when a form is first used (its script is ~40 KB and most visitors never
// send a form). Shared by the /docs request form and a layer's problem report.

export type Captcha = { token(): string | null; reset(): void };

/** Loads the script into the page once, then renders a widget into `el` (sitekey from the build). */
export function lazyTurnstile(el: HTMLElement, sitekey: string): Captcha & { load(): void } {
  let token: string | null = null;
  let widget: unknown = null;
  let asked = false;
  const render = () => {
    // @ts-expect-error Cloudflare's global
    widget = window.turnstile?.render(el, { sitekey, callback: (t: string) => { token = t; },
      'expired-callback': () => { token = null; } }) ?? null;
  };
  return {
    token: () => token,
    reset: () => {
      // @ts-expect-error Cloudflare's global
      if (widget != null) window.turnstile?.reset(widget);
      token = null;
    },
    load: () => {
      if (asked) return;
      asked = true;
      // @ts-expect-error Cloudflare's global
      if (window.turnstile) { render(); return; }
      const loading = document.querySelector<HTMLScriptElement>('script[data-turnstile]');
      if (loading) { loading.addEventListener('load', render, { once: true }); return; }
      const s = document.createElement('script');
      s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
      s.async = true;
      s.dataset.turnstile = '';
      s.onload = render;
      document.head.appendChild(s);
    },
  };
}

/** Why a form can't send yet ('' when it can): no Turnstile token, so the server would refuse it. */
export function notReady(token: string | null): string {
  return token ? '' : 'The verification check is still loading. Try again in a moment.';
}
