import { describe, it, expect } from 'vitest';
import { readBytes, readJson, TooLarge } from '../../shared/read-body';
import { onRequestPost as requestLayer } from '../functions/api/request-layer';
import { onRequestPost as layerFeedback } from '../functions/api/layer-feedback/[id]';
import { onRequestPost as rate } from '../functions/api/c/[id]/rate';
import { onRequestPost as searchTerms } from '../functions/api/search-terms';

// The small forms read a body only up to a cap, whether or not its length is declared.

const post = (body: BodyInit, url = 'https://bharatlas.com/x', headers = {}) =>
  new Request(url, { method: 'POST', body, headers, duplex: 'half' } as RequestInit);
function endless() {
  const seen = { bytes: 0 };
  const body = new ReadableStream<Uint8Array>({
    pull(c) { seen.bytes += 16_384; c.enqueue(new Uint8Array(16_384).fill(32)); if (seen.bytes > 20_000_000) c.close(); },
  });
  return { seen, body };
}

describe('readJson / readBytes', () => {
  it('reads an object; anything else is null', async () => {
    expect(await readJson(post('{"a":1}'), 100)).toEqual({ a: 1 });
    for (const bad of ['[1]', '3', 'null', 'nope', '']) expect(await readJson(post(bad), 100)).toBeNull();
  });
  it('keeps text split across chunks whole', async () => {
    const bytes = new TextEncoder().encode('{"a":"बेंगलुरु"}');
    const body = new ReadableStream<Uint8Array>({ start(c) { for (const b of bytes) c.enqueue(new Uint8Array([b])); c.close(); } });
    expect(await readJson(post(body), 100)).toEqual({ a: 'बेंगलुरु' });
  });
  it('a body that breaks off part way is not JSON, not a crash', async () => {
    const body = new ReadableStream<Uint8Array>({ pull(c) { c.error(new Error('connection lost')); } });
    expect(await readJson(post(body), 100)).toBeNull();
  });
  it('refuses a body over the cap, exactly at the cap is fine', async () => {
    expect(await readBytes(post('12345'), 5)).toHaveLength(5);
    expect(await readBytes(post('123456'), 5)).toBeInstanceOf(TooLarge);
  });
  it('stops reading soon after the cap when no length is declared', async () => {
    const { seen, body } = endless();
    expect(await readJson(post(body), 32_768)).toBeInstanceOf(TooLarge);
    expect(seen.bytes).toBeLessThan(200_000);
  });
});

describe('the small forms refuse a huge body without reading it all', () => {
  const ctx = (request: Request, params = {}) => ({ request, env: {}, params, waitUntil: () => {} }) as never;
  it.each([
    ['request-layer', requestLayer, {}, 413],
    ['layer-feedback', layerFeedback, { id: 'lgd_villages' }, 413],
    ['c/rate', rate, { id: 'abcdefgh12' }, 413],
    ['search-terms', searchTerms, {}, 204],   // it always answers 204
  ])('%s', async (_name, handler, params, status) => {
    const { seen, body } = endless();
    const res = await (handler as (c: never) => Promise<Response>)(ctx(post(body, undefined, { origin: 'https://bharatlas.com' }), params));
    expect(res.status).toBe(status);
    expect(seen.bytes).toBeLessThan(400_000);
  });
});
