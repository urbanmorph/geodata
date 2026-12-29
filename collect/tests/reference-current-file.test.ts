// A map keeps the id of its background layer and the file address of the day it was picked. The layer's tiles move to
// a new address when they are rebuilt, so the page asks bharatlas for the address of now and keeps the saved one for
// when it can't be had.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { currentTilesUrl } from '../src/geo/catalog';
import { appSource } from './app-source';

const SAVED = 'https://data.bharatlas.com/x/dams.old.pmtiles';
const NOW = 'https://data.bharatlas.com/x/dams.new.pmtiles';
const ref = { id: 'bm_dams', pmtiles_url: SAVED };
const answer = (body: unknown, status = 200) => vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { status }));
const layer = (url: unknown) => ({ data: { id: 'bm_dams', downloads: { pmtiles: { url } } } });

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

describe('the background layer of a map', () => {
  it('is read from the address the layer has now', async () => {
    const f = answer(layer(NOW));
    vi.stubGlobal('fetch', f);
    expect(await currentTilesUrl(ref)).toBe(NOW);
    expect(f.mock.calls[0][0]).toBe('https://bharatlas.com/api/v1/layers/bm_dams');
  });
  it('asks for the id as one part of the address, whatever it holds', async () => {
    const f = answer(layer(NOW));
    vi.stubGlobal('fetch', f);
    await currentTilesUrl({ id: '../a?b', pmtiles_url: SAVED });
    expect(f.mock.calls[0][0]).toBe('https://bharatlas.com/api/v1/layers/..%2Fa%3Fb');
  });
  it('falls back to the saved address when the layer is gone, has no tiles, or the answer is no use', async () => {
    for (const f of [answer({ error: 'not found' }, 404), answer({ data: { id: 'bm_dams', downloads: {} } }), answer({}), answer(layer('http://insecure/x.pmtiles')), answer(layer(5)),
      vi.fn(async () => new Response('<html>')), vi.fn(async () => { throw new TypeError('offline'); })]) {
      vi.stubGlobal('fetch', f);
      expect(await currentTilesUrl(ref)).toBe(SAVED);
    }
  });
  it('does not wait for ever on a slow connection', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', vi.fn((_u: string, init?: RequestInit) => new Promise((_r, no) => init?.signal?.addEventListener('abort', () => no(new Error('aborted'))))));
    const got = currentTilesUrl(ref);
    await vi.advanceTimersByTimeAsync(5000);
    expect(await got).toBe(SAVED);
  });
  it('is what the map page draws, off if it was switched off while loading', () => {
    expect(appSource()).toMatch(/currentTilesUrl\(ref\)/);
    expect(appSource()).toMatch(/addReferenceOverlay\(S\.map, url\)[\s\S]{0,200}setReferenceVisible\(S\.map, refShown\(\)\)/);
  });
});
