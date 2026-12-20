// The answer above the home search's results: a ward by its name (ward-names.ts) or a town (town-names.ts).
// A whole town name answers before a ward name, a ward name before the start of a town's; a name that is both
// a town and a ward ("Hussainabad": a Jharkhand town, a Lucknow ward) lists both. Pure: main.ts owns the DOM.
import { type WardHit, nameKey, wardItemHtml, wardNamesHtml } from './ward-names';
import { type TownHit, answerListHtml, townItemHtml, townsHtml } from './town-names';

export function searchAnswerHtml(wards: WardHit[], towns: TownHit[]): string {
  const exact = towns.filter((t) => t.exact);
  if (!exact.length) return wardNamesHtml(wards) || townsHtml(towns);
  const keys = new Set(exact.map((t) => nameKey(t.name)));
  const sameWards = wards.filter((w) => keys.has(nameKey(w.name)));
  if (!sameWards.length) return townsHtml(exact);
  return answerListHtml('Places matching your search', [...sameWards.map(wardItemHtml), ...exact.map(townItemHtml)]);
}
