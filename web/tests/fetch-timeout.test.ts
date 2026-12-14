// Browser API calls give up after a time limit, so a stalled connection ends
// in a plain message instead of a spinner that never stops (src/util.ts).
import { describe, it, expect, vi, afterEach } from 'vitest';
import { fetchWithTimeout, isTimeout, TIMEOUT_MESSAGE } from '../src/util';

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

/** A fetch that never answers until its signal aborts, then rejects with the signal's reason. */
function stalledFetch() {
  const calls: RequestInit[] = [];
  const fn = vi.fn((_url: string, init: RequestInit = {}) => {
    calls.push(init);
    return new Promise<Response>((_ok, fail) => {
      const s = init.signal;
      if (s?.aborted) return fail(s.reason);
      s?.addEventListener('abort', () => fail(s.reason), { once: true });
    });
  });
  vi.stubGlobal('fetch', fn);
  return { fn, calls };
}

describe('fetchWithTimeout', () => {
  it('answers as fetch does when the server replies in time', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{"a":1}', { status: 200 })));
    const r = await fetchWithTimeout('/api/x');
    expect(await r.json()).toEqual({ a: 1 });
  });

  it('passes method, headers and body through', async () => {
    const fn = vi.fn(async () => new Response('', { status: 201 }));
    vi.stubGlobal('fetch', fn);
    await fetchWithTimeout('/api/x', { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}' });
    expect(fn).toHaveBeenCalledWith('/api/x', expect.objectContaining({ method: 'POST', body: '{}' }));
  });

  it('a stalled call fails after the limit with the plain timeout message', async () => {
    vi.useFakeTimers();
    stalledFetch();
    const p = fetchWithTimeout('/api/x', {}, 15000);
    const caught = p.catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(14999);
    let settled = false;
    void caught.then(() => { settled = true; });
    await Promise.resolve();
    expect(settled).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    const e = await caught;
    expect(isTimeout(e)).toBe(true);
    expect((e as Error).message).toBe(TIMEOUT_MESSAGE);
  });

  it('defaults to 15 seconds', async () => {
    vi.useFakeTimers();
    stalledFetch();
    const caught = fetchWithTimeout('/api/x').catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(15000);
    expect(isTimeout(await caught)).toBe(true);
  });

  it("the caller's own abort still aborts, and is not reported as a timeout", async () => {
    stalledFetch();
    const ctrl = new AbortController();
    const caught = fetchWithTimeout('/api/x', { signal: ctrl.signal }).catch((e: unknown) => e);
    ctrl.abort();
    const e = await caught;
    expect(isTimeout(e)).toBe(false);
    expect((e as Error).name).toBe('AbortError');
  });

  it('an already aborted caller signal never waits', async () => {
    stalledFetch();
    const ctrl = new AbortController();
    ctrl.abort();
    const e = await fetchWithTimeout('/api/x', { signal: ctrl.signal }).catch((x: unknown) => x);
    expect(isTimeout(e)).toBe(false);
  });

  it('a network failure is passed on as it is', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch'); }));
    const e = await fetchWithTimeout('/api/x').catch((x: unknown) => x);
    expect(e).toBeInstanceOf(TypeError);
    expect(isTimeout(e)).toBe(false);
  });

  it('a body that stalls after the headers also times out', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', vi.fn(async (_u: string, init: RequestInit) => {
      const body = new ReadableStream({
        start(c) {
          init.signal?.addEventListener('abort', () => c.error(init.signal!.reason), { once: true });
        },
      });
      return new Response(body, { status: 200 });
    }));
    const r = await fetchWithTimeout('/api/x', {}, 1000);
    const caught = r.json().catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(1000);
    expect(isTimeout(await caught)).toBe(true);
  });

  it('isTimeout is false for other things', () => {
    expect(isTimeout(null)).toBe(false);
    expect(isTimeout('TimeoutError')).toBe(false);
    expect(isTimeout(new Error('x'))).toBe(false);
  });
});
