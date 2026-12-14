// One idempotency key per Contribute form fill, sent as client_key. A send
// whose reply is lost and is sent again carries the same key, so /api/submit
// answers with the submission the first send made (and a fresh admin token)
// instead of making a second one. A new file, a reset or a success starts a
// new key. The key lives only in this page's memory.

/** A random key /api/submit accepts (16 to 64 letters, digits or dashes). */
export function newSubmitKey(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  return [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, '0')).join('');
}

export function submitKeyHolder(make: () => string = newSubmitKey) {
  let key: string | null = null;
  return {
    /** The key of the current fill, made on first use. */
    current: (): string => (key ??= make()),
    /** Start a new fill: the next send gets a new key. */
    forget: (): void => { key = null; },
  };
}
