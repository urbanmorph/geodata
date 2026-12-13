import { describe, it, expect, vi, afterEach } from 'vitest';
import { verifyTurnstile } from '../functions/lib/turnstile';

function okFetch(body: object) {
  return async () =>
    new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    });
}

describe('verifyTurnstile', () => {
  it('returns true when Cloudflare reports success', async () => {
    expect(await verifyTurnstile('valid', 'secret', okFetch({ success: true }))).toBe(true);
  });

  it('returns false when Cloudflare reports failure', async () => {
    expect(
      await verifyTurnstile('bad', 'secret', okFetch({ success: false, 'error-codes': ['invalid-input-response'] })),
    ).toBe(false);
  });

  it('returns false when the token is missing / empty', async () => {
    expect(await verifyTurnstile('', 'secret', okFetch({ success: true }))).toBe(false);
    expect(await verifyTurnstile(null as unknown as string, 'secret', okFetch({ success: true }))).toBe(false);
  });

  it('returns false on non-2xx response', async () => {
    const errFetch = async () => new Response('boom', { status: 500 });
    expect(await verifyTurnstile('valid', 'secret', errFetch)).toBe(false);
  });

  it('returns false on network throw', async () => {
    const throwFetch = async () => {
      throw new Error('network');
    };
    expect(await verifyTurnstile('valid', 'secret', throwFetch)).toBe(false);
  });

  it('posts secret + token to siteverify as form-encoded body', async () => {
    let capturedUrl = '';
    let capturedBody = '';
    const fetchFn = async (url: string, init: RequestInit) => {
      capturedUrl = url;
      capturedBody = init.body as string;
      return new Response(JSON.stringify({ success: true }), { status: 200 });
    };
    await verifyTurnstile('the-token', 'the-secret', fetchFn);
    expect(capturedUrl).toContain('siteverify');
    expect(capturedBody).toContain('secret=the-secret');
    expect(capturedBody).toContain('response=the-token');
  });
});

describe('verifyTurnstile when Cloudflare is slow or the secret is missing', () => {
  afterEach(() => vi.restoreAllMocks());
  const logs = () => vi.spyOn(console, 'log').mockImplementation(() => {});

  it('sends a time limit (5 s by default) with the siteverify call', async () => {
    let signal: AbortSignal | null | undefined;
    await verifyTurnstile('t', 's', async (_u, init) => { signal = init.signal; return new Response('{"success":true}'); });
    expect(signal).toBeInstanceOf(AbortSignal);
  });

  it('a siteverify call that never answers fails closed after the limit, logged as a timeout', async () => {
    const log = logs();
    const hang = (_u: string, init: RequestInit) => new Promise<Response>((_ok, fail) =>
      init.signal?.addEventListener('abort', () => fail(init.signal!.reason), { once: true }));
    const started = Date.now();
    expect(await verifyTurnstile('t', 's', hang, 30)).toBe(false);
    expect(Date.now() - started).toBeLessThan(1000);
    const line = JSON.parse(String(log.mock.calls.at(-1)?.[0]));
    expect(line).toEqual({ event: 'turnstile', outcome: 'timeout' });
  });

  it('a network failure is logged apart from a timeout', async () => {
    const log = logs();
    expect(await verifyTurnstile('t', 's', async () => { throw new Error('network'); })).toBe(false);
    expect(JSON.parse(String(log.mock.calls.at(-1)?.[0]))).toEqual({ event: 'turnstile', outcome: 'error', detail: 'network' });
  });

  it('no secret: fails closed without asking Cloudflare, with one config error per isolate', async () => {
    vi.resetModules();
    const { verifyTurnstile: fresh } = await import('../functions/lib/turnstile');
    const err = vi.spyOn(console, 'error').mockImplementation(() => {});
    const fetchFn = vi.fn();
    expect(await fresh('t', '', fetchFn)).toBe(false);
    expect(await fresh('t', '', fetchFn)).toBe(false);
    expect(fetchFn).not.toHaveBeenCalled();
    expect(err).toHaveBeenCalledTimes(1);
    expect(JSON.parse(String(err.mock.calls[0][0]))).toMatchObject({ event: 'turnstile', outcome: 'config_error' });
  });
});
