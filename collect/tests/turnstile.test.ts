// @vitest-environment happy-dom
// @vitest-environment-options {"url":"https://collect.bharatlas.com/c/abc"}
// The spam check never stalls a send: a Turnstile script that never loads
// gives up on the same 9 s clock as a widget that never answers.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { turnstileToken } from '../src/turnstile';

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

describe('turnstileToken', () => {
  it('answers with no token when the script never loads', async () => {
    vi.useFakeTimers();
    vi.spyOn(document.head, 'appendChild').mockImplementation((n) => n); // the script never arrives
    const p = turnstileToken();
    await vi.advanceTimersByTimeAsync(9_001);
    expect(await p).toBe('');
  });

  it('returns the token the widget solves, and removes the widget', async () => {
    const removed: string[] = [];
    window.turnstile = {
      render: (_el, opts) => { setTimeout(() => (opts.callback as (t: string) => void)('tok_1'), 10); return 'w1'; },
      execute: () => {},
      remove: (id) => void removed.push(id),
    };
    expect(await turnstileToken()).toBe('tok_1');
    expect(removed).toEqual(['w1']);
    delete window.turnstile;
  });

  it('a widget that never answers gives up on the same clock', async () => {
    vi.useFakeTimers();
    window.turnstile = { render: () => 'w2', execute: () => {}, remove: () => {} };
    const p = turnstileToken();
    await vi.advanceTimersByTimeAsync(9_001);
    expect(await p).toBe('');
    delete window.turnstile;
  });
});
