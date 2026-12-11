// Hidden fields ("deleted": true on the form). A field is hidden, never removed,
// so two rules hold everywhere answers are read or written:
//   - hiding a field never loses its data: a write keeps the saved hidden values;
//   - only the map's owner sees hidden values: lists for shared links, photos
//     and the published file leave them out.
// Every server path uses these helpers (tests/functions/hidden-fields.test.ts).

import type { Field } from './validate-record';

/** The form's hidden fields. */
export const hiddenFields = (fields: Field[]): Field[] => fields.filter((f) => f.deleted);

/** The fields still on the form (what people fill in and see). */
export const visibleFields = (fields: Field[]): Field[] => fields.filter((f) => !f.deleted);

/** The keys of the form's hidden fields. */
export const hiddenKeys = (fields: Field[]): Set<string> => new Set(hiddenFields(fields).map((f) => f.key));

/** Answers without the hidden fields (the same object when none is hidden). */
export function withoutHidden(props: Record<string, unknown>, fields: Field[]): Record<string, unknown> {
  const hidden = hiddenKeys(fields);
  return hidden.size ? Object.fromEntries(Object.entries(props).filter(([k]) => !hidden.has(k))) : props;
}

/** New answers with the saved values of hidden fields kept (a form never sends
 *  them, since they are not on it any more). New answers win on a clash. */
export function keepHidden(saved: Record<string, unknown>, next: Record<string, unknown>, fields: Field[]): Record<string, unknown> {
  const kept = Object.fromEntries(hiddenFields(fields).filter((f) => saved[f.key] !== undefined).map((f) => [f.key, saved[f.key]]));
  return { ...kept, ...next };
}
