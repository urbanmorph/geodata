/** The Contribute form's fields /api/submit refuses when empty (functions/lib/validate-server.ts): a name, theme,
 *  licence and attribution always, and the source URL unless the layer is original work (then that field is an
 *  optional note on the method). The page marks these and sets their required attribute from this list. */
const ALWAYS = ['name', 'category', 'license', 'attribution'] as const;

export const submitRequired = (isOriginal: boolean): readonly string[] =>
  isOriginal ? ALWAYS : [...ALWAYS, 'source_url'];
