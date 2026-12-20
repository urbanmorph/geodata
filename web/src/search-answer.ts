// The answer above the home search's results: a town (town-names.ts), a ward of a city ward map by its name
// (ward-names.ts) or a ward of any other town by its name (town-wards.ts). A whole town name answers first, then
// a city map's ward, then another town's ward, then the start of a town's name; a name that is both a town and a
// ward ("Hussainabad": a Jharkhand town, a Lucknow ward) lists both. Pure: main.ts owns the DOM.
import { type WardHit, nameKey, wardItemHtml, wardNamesHtml } from './ward-names';
import { type TownHit, answerListHtml, townItemHtml, townsHtml } from './town-names';
import { type TownWard, townWardItemHtml, townWardsHtml } from './town-wards';

export function searchAnswerHtml(wards: WardHit[], towns: TownHit[], townWards: TownWard[] = []): string {
  const exact = towns.filter((t) => t.exact);
  if (!exact.length) return wardNamesHtml(wards) || townWardsHtml(townWards) || townsHtml(towns);
  const keys = new Set(exact.map((t) => nameKey(t.name)));
  const same = [...wards.filter((w) => keys.has(nameKey(w.name))).map(wardItemHtml),
    ...townWards.filter((w) => keys.has(nameKey(w.name))).map(townWardItemHtml)];
  if (!same.length) return townsHtml(exact);
  return answerListHtml('Places matching your search', [...same, ...exact.map(townItemHtml)]);
}
