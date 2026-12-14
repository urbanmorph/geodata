// Cloudflare Turnstile siteverify call. Fails closed on any error path: a
// missing secret, a slow or failed siteverify call, or an answer that is not
// success. Each failure that is not the visitor's is one JSON log line.

type FetchFn = (url: string, init: RequestInit) => Promise<Response>;

const SITEVERIFY_URL = 'https://challenges.cloudflare.com/turnstile/v0/siteverify';
/** Siteverify answers in well under a second; past this a form's send gives up. */
const SITEVERIFY_TIMEOUT_MS = 5000;

let warnedNoSecret = false;

export async function verifyTurnstile(
  token: string | null | undefined,
  secret: string,
  fetchFn: FetchFn = fetch,
  timeoutMs = SITEVERIFY_TIMEOUT_MS,
): Promise<boolean> {
  if (!secret) {
    // A deploy without TURNSTILE_SECRET refuses every form: say so once per isolate, not once per request.
    if (!warnedNoSecret) {
      warnedNoSecret = true;
      console.error(JSON.stringify({ event: 'turnstile', outcome: 'config_error', detail: 'TURNSTILE_SECRET is not set; every form is refused' }));
    }
    return false;
  }
  if (!token || typeof token !== 'string') return false;
  const body = `secret=${encodeURIComponent(secret)}&response=${encodeURIComponent(token)}`;
  const signal = AbortSignal.timeout(timeoutMs);
  try {
    const r = await fetchFn(SITEVERIFY_URL, {
      method: 'POST',
      headers: { 'content-type': 'application/x-www-form-urlencoded' },
      body,
      signal,
    });
    if (!r.ok) {
      console.log(JSON.stringify({ event: 'turnstile', outcome: 'http_error', status: r.status }));
      return false;
    }
    const j = (await r.json()) as { success?: boolean };
    return j.success === true;
  } catch (e) {
    // The signal says whether the limit ran out (a runtime may reject with a bare AbortError).
    console.log(JSON.stringify(signal.aborted
      ? { event: 'turnstile', outcome: 'timeout' }
      : { event: 'turnstile', outcome: 'error', detail: e instanceof Error ? e.message : String(e) }));
    return false;
  }
}
