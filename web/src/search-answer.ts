// The answer above the home search's results: a town (town-names.ts), a ward of a city ward map by its name
// (ward-names.ts) or a ward of any other town by its name (town-wards.ts). A whole town name answers first, then
// a city map's ward, then another town's ward, then the start of a town's name; a name that is both a town and a
// ward ("Hussainabad": a Jharkhand town, a Lucknow ward) lists both. Pure: main.ts owns the DOM.
import { type WardHit, nameKey, wardItemHtml, wardNamesHtml } from './ward-names';
import { type TownHit, answerListHtml, townItemHtml, townsHtml } from './town-names';
import { type TownWard, townWardItemHtml, townWardsHtml } from './town-wards';
import type { Place } from './name-index';
import { findUrl } from './map-search';
import { escapeHtml as esc } from '../../shared/format.mjs';

/** The map a pincode opens on, and is looked up in. */
export const PINCODE_LAYER = 'datagov_pincodes';

/** The pincode in a search ("560034", "agara 560034"), or null: six digits that stand alone, none starts with 0. */
export const pincodeIn = (raw: string): string | null => /(?:^|\D)([1-9]\d{5})(?!\d)/.exec(raw)?.[1] ?? null;

/** "560034: Agara, Bangalore South, Karnataka", with a link that opens the pincode map on it; '' when the map has none. */
export function pincodeHtml(pin: string, places: Place[]): string {
  const p = places.find((x) => x.name === pin);
  if (!p) return '';
  return `<p class="ward-answer__title">Pincode <strong>${esc(pin)}</strong></p>` +
    `<p class="ward-answer__meta">${esc(p.context)}</p>` +
    `<a class="btn btn--fill ward-answer__go" href="${esc(findUrl(`https://bharatlas.com/view/${PINCODE_LAYER}`, p))}">View map</a>`;
}

/** Whether a comma search ("madhopur, muzaffarpur") is still open to a village: no whole town answers it, and no
 *  ward found is in a town or city it names. A ward of the name in some other town is not what was asked. */
export function wantsVillage(raw: string, wards: WardHit[], towns: TownHit[], townWards: TownWard[]): boolean {
  const asked = nameKey(raw);
  return raw.includes(',') && !towns.some((t) => t.exact)
    && ![...wards.map((w) => w.city), ...townWards.map((w) => w.town)].some((t) => nameKey(t) && asked.includes(nameKey(t)));
}

export function searchAnswerHtml(wards: WardHit[], towns: TownHit[], townWards: TownWard[] = []): string {
  const exact = towns.filter((t) => t.exact);
  if (!exact.length) return wardNamesHtml(wards) || townWardsHtml(townWards) || townsHtml(towns);
  const keys = new Set(exact.map((t) => nameKey(t.name)));
  const same = [...wards.filter((w) => keys.has(nameKey(w.name))).map(wardItemHtml),
    ...townWards.filter((w) => keys.has(nameKey(w.name))).map(townWardItemHtml)];
  if (!same.length) return townsHtml(exact);
  return answerListHtml('Places matching your search', [...same, ...exact.map(townItemHtml)]);
}
