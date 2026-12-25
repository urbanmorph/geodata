// The live download total from D1, on home and /docs. The baked value stays if the
// fetch fails. Once per page load.
import { fmtCount } from './format-hints';

let liveCountsRequested = false;
export function refreshLiveCounts(): void {
  if (liveCountsRequested) return;
  liveCountsRequested = true;
  fetch('/api/dl/counts').then(async (r) => {
    if (!r.ok) return;
    const all = await r.json() as { _total?: unknown };
    // Refill the search-meta running total from the live count. The baked value
    // is a build-time snapshot; #dl-total is its own slot so we replace just the
    // " · <count> downloads" part (the API queries sit in #api-total). The count
    // is built from a number, so innerHTML here is safe (no user input).
    const total = typeof all._total === 'number' ? all._total : 0;
    const slot = document.getElementById('dl-total');
    if (slot && total > 0) {
      slot.innerHTML = ` · <span class="search-meta__count">${fmtCount(total)}</span> downloads`;
    }
    // And /docs' "N downloads so far." line.
    const docsTotal = document.getElementById('docs-dl-total');
    if (docsTotal && total > 0) docsTotal.textContent = fmtCount(total);
  }).catch(() => {});
}
