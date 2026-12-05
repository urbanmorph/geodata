// The three form cards on /take-part and the URL hash that names each, so a link lands on the right form.
// Kept apart from the form's code so /docs can send its old #request, #support and #grants links on
// (docs-redirect.ts) without loading the form.

export type Kind = 'new' | 'support' | 'grant';

export const KIND_HASH: Record<Kind, string> = { new: '#request', support: '#support', grant: '#grants' };

/** The card a hash names, or null for any other hash. */
export function kindOfHash(hash: string): Kind | null {
  return (Object.keys(KIND_HASH) as Kind[]).find((k) => KIND_HASH[k] === hash) ?? null;
}
