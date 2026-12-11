/** A load run once and shared by every caller; a failed one is forgotten, so
 *  the next call tries again (the catalog, the layer index, the map themes). */
export function memoRetry<T>(load: () => Promise<T>): () => Promise<T> {
  let pending: Promise<T> | null = null;
  return () =>
    (pending ??= load().catch((e: unknown) => {
      pending = null;
      throw e;
    }));
}

const NOTHING = Symbol('nothing found');

/** memoRetry for a load that may find nothing: a null result or a failure
 *  resolves null and is forgotten, so the next call tries again (the Filter
 *  panel's columns, audit B3). A failure goes to `onError`. */
export function memoFound<T>(
  load: () => Promise<T | null>,
  onError: (e: unknown) => void = () => {},
): () => Promise<T | null> {
  const found = memoRetry(async () => {
    const v = await load();
    if (v == null) throw NOTHING;
    return v;
  });
  return () =>
    found().catch((e: unknown) => {
      if (e !== NOTHING) onError(e);
      return null;
    });
}
