// A ward map's ward list in the About panel: folded into "All N wards", with a
// box that filters by number or name, and each ward a button that flies the map
// to it (map.ts). The full crawlable table is the page's own server-rendered
// article (functions/lib/view-dataset.ts buildWardTable), not this.
import { escapeHtml as esc } from '../../shared/format.mjs';
import { wardNameHtml, wardSourceHtml, type WardIndex, type WardRow } from '../functions/lib/view-dataset';

type Row = Pick<WardRow, 'no' | 'name' | 'areas' | 'group' | 'nameLocal' | 'localities'>;

const wardLabel = (no: string) => (/^ward\b/i.test(no) ? no : `Ward ${no}`);

/** The folded list, or '' when the layer has no ward index. */
export function wardListHtml(
  idx: (Pick<WardIndex, 'updated' | 'areasSource' | 'namesSource' | 'nameLocalLang'> & { rows: Row[] }) | null | undefined,
): string {
  const rows = idx?.rows ?? [];
  if (!rows.length) return '';
  const items = rows
    .map((r, i) => {
      // its name (and the name in the local script), else the official localities, else OpenStreetMap's areas
      const name = r.name || r.nameLocal
        ? wardNameHtml(r, idx!.nameLocalLang, 'ward-list__local')
        : esc((r.localities?.length ? r.localities : r.areas ?? []).join(', '));
      return `<li><button type="button" class="ward-list__row" data-ward="${i}">` +
        `<span class="ward-list__no">${esc(wardLabel(r.no))}</span>` +
        (name ? `<span class="ward-list__name">${name}</span>` : '') +
        (r.group ? `<span class="ward-list__group">${esc(r.group)}</span>` : '') +
        `</button></li>`;
    })
    .join('');
  const n = rows.length;
  const src = wardSourceHtml({ ...idx, rows }).trim();
  return `<details class="ward-list"><summary class="ward-list__sum">All ${n} ward${n === 1 ? '' : 's'}</summary>` +
    `<label class="ward-list__find">Find a ward <input type="search" class="ward-list__input" data-ward-filter ` +
    `placeholder="Number or name" autocomplete="off" enterkeyhint="search"></label>` +
    `<p class="ward-list__count" data-ward-count aria-live="polite"></p>` +
    `<ul class="ward-list__rows">${items}</ul>` +
    (src ? `<p class="ward-list__src">${src}</p>` : '') + `</details>`;
}

const norm = (s: string) => s.toLowerCase().replace(/\s+/g, ' ').trim();

/** Whether a ward matches the filter box: a number from its start ("1" finds 1, 12, 105; "ward 12" too),
 *  otherwise the name (either script), the localities, the OpenStreetMap areas or the group anywhere, ignoring case. */
export function wardMatches(r: Row, q: string): boolean {
  const query = norm(q).replace(/^ward\s*(no\.?\s*)?/, '');
  if (!query) return true;
  if (/^\d+$/.test(query)) return norm(r.no).replace(/^ward\s*/, '').startsWith(query);
  return [r.name, r.nameLocal ?? '', r.group ?? '', ...(r.localities ?? []), ...(r.areas ?? [])]
    .some((s) => norm(s).includes(query));
}

/** Wires the folded list in `root`: the box filters the rows, a row's button calls `pick` with its row. */
export function wireWardList(root: HTMLElement, rows: Row[], pick: (row: number) => void): void {
  const input = root.querySelector<HTMLInputElement>('[data-ward-filter]');
  const count = root.querySelector<HTMLElement>('[data-ward-count]');
  const items = [...root.querySelectorAll<HTMLButtonElement>('.ward-list__row')];
  input?.addEventListener('input', () => {
    // the box to the top of the panel, so the matches show under it (on a phone, above the keyboard)
    input.closest('label')?.scrollIntoView({ block: 'start' });
    let shown = 0;
    for (const b of items) {
      const hit = wardMatches(rows[Number(b.dataset.ward)], input.value);
      b.parentElement!.hidden = !hit;
      if (hit) shown++;
    }
    if (count) count.textContent = input.value.trim() ? (shown ? `${shown} of ${rows.length}` : 'No ward matches') : '';
  });
  root.querySelector('.ward-list__rows')?.addEventListener('click', (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>('.ward-list__row');
    if (b) pick(Number(b.dataset.ward));
  });
}
