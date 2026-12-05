// The "Useful" toggle on community layers (/layers cards and /c/<id>), the same control and wording as a
// layer's About panel (web/src/layer-feedback.ts): a bare "Useful" until the first vote, the count after.
// public/c-vote.js wires every one to /api/c/<id>/rate; .useful-toggle is styled in shared-chrome TOKENS.
import { escapeHtml as esc } from './format.mjs';

/** The count beside "Useful": nothing until the first vote. */
export function usefulCount(n) {
  return n > 0 ? String(n) : '';
}

/** The button for submission `id`, with its count at build or render time. */
export function usefulButtonHtml(id, count) {
  return `<button type="button" class="btn btn--line useful-toggle" data-vote-id="${esc(id)}" aria-pressed="false">` +
    `Useful <span class="useful-toggle__count">${usefulCount(count)}</span></button>`;
}
