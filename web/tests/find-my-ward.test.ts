import { describe, it, expect, vi } from 'vitest';
import { wardLayerAt, findMyWard, wireFindMyWard } from '../src/find-my-ward';

const locateResp = (wards: string[]) => ({
  results: {
    boundaries: [{ layer_id: 'lgd_states' }],
    'city-wards': wards.map((id) => ({ layer_id: id })),
  },
});

describe('wardLayerAt', () => {
  it('picks the ward layer that covers the point', () => {
    expect(wardLayerAt(locateResp(['wards_ahmedabad']))).toBe('wards_ahmedabad');
  });

  it('returns null where no ward map covers the point', () => {
    expect(wardLayerAt(locateResp([]))).toBeNull();
    expect(wardLayerAt({ results: {} })).toBeNull();
    expect(wardLayerAt(null)).toBeNull();
  });
});

describe('findMyWard', () => {
  const okFetch = (body: unknown) => vi.fn().mockResolvedValue({ ok: true, json: async () => body });

  it('asks for the location synchronously, inside the tap (iPhone drops it after an await)', () => {
    const getCurrentPosition = vi.fn();
    findMyWard({ geolocation: { getCurrentPosition }, fetch: okFetch({}), go: vi.fn(), say: vi.fn() });
    expect(getCurrentPosition).toHaveBeenCalledTimes(1);
  });

  it('opens the ward map at the point, which shows the ward', async () => {
    const go = vi.fn();
    const fetch = okFetch(locateResp(['wards_ahmedabad']));
    await new Promise<void>((done) => {
      findMyWard({
        geolocation: { getCurrentPosition: (ok) => ok({ coords: { latitude: 23.05631, longitude: 72.55842 } }) },
        fetch,
        go: (url) => { go(url); done(); },
        say: vi.fn(),
      });
    });
    expect(fetch).toHaveBeenCalledWith('/api/v1/locate?lat=23.05631&lng=72.55842');
    expect(go).toHaveBeenCalledWith('/view/wards_ahmedabad?at=23.05631,72.55842');
  });

  it('says so when no ward map covers the spot, with a link to everything there', async () => {
    const say = vi.fn();
    await new Promise<void>((done) => {
      findMyWard({
        geolocation: { getCurrentPosition: (ok) => ok({ coords: { latitude: 26.1, longitude: 91.7 } }) },
        fetch: okFetch(locateResp([])),
        go: vi.fn(),
        say: (msg) => { say(msg); if (!msg.startsWith('Finding')) done(); },
      });
    });
    expect(say).toHaveBeenLastCalledWith(expect.stringMatching(/No ward map covers your location yet/));
  });

  it('explains a refused permission', () => {
    const say = vi.fn();
    findMyWard({
      geolocation: { getCurrentPosition: (_ok, err) => err?.({ code: 1, PERMISSION_DENIED: 1 }) },
      fetch: okFetch({}),
      go: vi.fn(),
      say,
    });
    expect(say).toHaveBeenLastCalledWith(expect.stringMatching(/Location permission denied/));
  });
});

describe('findMyWard: slow or failed lookups', () => {
  it('a lookup that timed out says so plainly', async () => {
    const timeout = Object.assign(new Error('This is taking too long. Check your connection and try again.'), { name: 'TimeoutError' });
    const said: string[] = [];
    await new Promise<void>((done) => {
      findMyWard({
        geolocation: { getCurrentPosition: (ok) => ok({ coords: { latitude: 23, longitude: 72 } }) },
        fetch: vi.fn().mockRejectedValue(timeout),
        go: vi.fn(),
        say: (m) => { said.push(m); if (!m.startsWith('Finding')) done(); },
      });
    });
    expect(said.at(-1)).toBe('This is taking too long. Check your connection and try again.');
  });

  it('calls done once the lookup ends, whatever the outcome', async () => {
    for (const fetch of [vi.fn().mockRejectedValue(new TypeError('x')), vi.fn().mockResolvedValue({ ok: false, json: async () => ({}) })]) {
      await new Promise<void>((done) => {
        findMyWard({
          geolocation: { getCurrentPosition: (ok) => ok({ coords: { latitude: 23, longitude: 72 } }) },
          fetch, go: vi.fn(), say: vi.fn(), done,
        });
      });
    }
    const done = vi.fn();
    findMyWard({ geolocation: { getCurrentPosition: (_ok, err) => err?.({ code: 2, PERMISSION_DENIED: 1 }) }, fetch: vi.fn(), go: vi.fn(), say: vi.fn(), done });
    expect(done).toHaveBeenCalledTimes(1);
  });
});

describe('wireFindMyWard: one lookup at a time', () => {
  const fakeBtn = () => {
    let click: () => void = () => {};
    return {
      disabled: false,
      addEventListener: (_t: string, fn: () => void) => { click = fn; },
      click: () => click(),
    };
  };
  const fakeStatus = () => ({ hidden: true, textContent: '' });

  it('disables the button while a lookup runs, so a double tap starts one lookup', async () => {
    const btn = fakeBtn();
    let answer!: (v: { ok: boolean; json(): Promise<unknown> }) => void;
    const fetch = vi.fn(() => new Promise<{ ok: boolean; json(): Promise<unknown> }>((r) => { answer = r; }));
    const getCurrentPosition = vi.fn((ok: (p: { coords: { latitude: number; longitude: number } }) => void) =>
      ok({ coords: { latitude: 23, longitude: 72 } }));
    wireFindMyWard(btn as never, fakeStatus() as never, { geolocation: { getCurrentPosition }, fetch, go: vi.fn() });
    btn.click();
    expect(btn.disabled).toBe(true);
    btn.click();
    expect(getCurrentPosition).toHaveBeenCalledTimes(1);
    answer({ ok: false, json: async () => ({}) });
    await new Promise((r) => setTimeout(r, 0));
    expect(btn.disabled).toBe(false);
  });

  it('comes back after 30 s even if the browser never answers the location request', () => {
    vi.useFakeTimers();
    try {
      const btn = fakeBtn();
      wireFindMyWard(btn as never, fakeStatus() as never, { geolocation: { getCurrentPosition: vi.fn() }, fetch: vi.fn(), go: vi.fn() });
      btn.click();
      expect(btn.disabled).toBe(true);
      vi.advanceTimersByTime(30000);
      expect(btn.disabled).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });
});
