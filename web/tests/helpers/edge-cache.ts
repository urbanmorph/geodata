// An in-memory stand-in for the Workers Cache API: `cache` (caches.default),
// the `store` behind it, and `default`, so the whole object can be stubbed as
// the global `caches` (vi.stubGlobal('caches', memoryCache())).
import type { EdgeCache } from '../../functions/lib/edge-cache';

export function memoryCache() {
  const store = new Map<string, Response>();
  const cache: EdgeCache = {
    async match(key) { return store.get(String(key))?.clone(); },
    async put(key, res) { store.set(String(key), res); },
  };
  return { cache, store, default: cache };
}
