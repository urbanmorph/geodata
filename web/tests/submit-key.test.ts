import { describe, it, expect, vi, afterEach } from 'vitest';
import { submitKeyHolder, newSubmitKey } from '../src/submit-key';
import { CLIENT_KEY } from '../functions/lib/submit-helpers';

// The Contribute form sends one key per form fill, so a send whose reply was
// lost, sent again, answers with the first submission instead of a second one.

afterEach(() => vi.unstubAllGlobals());

describe('submitKeyHolder', () => {
  it('keeps the same key for every retry of one fill', () => {
    const keys = submitKeyHolder();
    const k = keys.current();
    expect(keys.current()).toBe(k);
    expect(keys.current()).toBe(k);
  });

  it('starts a new key after forget (a success, a new file, a reset)', () => {
    const keys = submitKeyHolder();
    const k = keys.current();
    keys.forget();
    expect(keys.current()).not.toBe(k);
  });

  it('makes no key until one is needed', () => {
    const make = vi.fn(() => 'k'.repeat(32));
    const keys = submitKeyHolder(make);
    keys.forget();
    expect(make).not.toHaveBeenCalled();
    keys.current();
    keys.current();
    expect(make).toHaveBeenCalledTimes(1);
  });
});

describe('newSubmitKey', () => {
  it('is a key the server accepts', () => {
    expect(newSubmitKey()).toMatch(CLIENT_KEY);
  });

  it('falls back to getRandomValues where randomUUID is missing (older browsers)', () => {
    vi.stubGlobal('crypto', { getRandomValues: (a: Uint8Array) => a.fill(171) });
    const k = newSubmitKey();
    expect(k).toBe('ab'.repeat(16));
    expect(k).toMatch(CLIENT_KEY);
  });
});
