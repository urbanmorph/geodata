// The real name nearest to a misspelt one. The names come from our own data (places, layers), never a list of
// spellings. Both sides are read as search keys (place-names.mjs), which already forgive ee/i, oo/u and doubled
// letters, so what is left is a letter wrong, missing or extra.
import { nameKey } from '../../shared/place-names.mjs';

/** How many letters may differ: none in a short word, where another real word is always near. */
const allowed = (len: number): number => (len < 5 ? 0 : len < 10 ? 1 : 2);

/** Letters added, dropped, changed or two swapped to turn a into b; more than `max` reads max + 1. */
export function distance(a: string, b: string, max: number): number {
  if (Math.abs(a.length - b.length) > max) return max + 1;
  let before: number[] = [];
  let prev = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const row = [i];
    for (let j = 1; j <= b.length; j++) {
      row[j] = Math.min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) row[j] = Math.min(row[j], before[j - 2] + 1);
    }
    if (Math.min(...row) > max) return max + 1;
    before = prev;
    prev = row;
  }
  return prev[b.length];
}

export type Names = { key: string; name: string }[];
export const namesOf = (names: Iterable<string>): Names => [...new Set(names)].map((name) => ({ key: nameKey(name), name })).filter((n) => n.key.length >= 3);

/** The nearest name, or null when none is near enough or the word is itself one. The first letter must agree:
 *  people seldom get that wrong, and it keeps other words out. Names listed first win a tie. */
export function closest(word: string, names: Names): string | null {
  const key = nameKey(word);
  const max = allowed(key.length);
  if (!max) return null;
  let best: string | null = null;
  let least = max + 1;
  for (const n of names) {
    if (n.key[0] !== key[0]) continue;
    const d = distance(key, n.key, least - 1);
    if (d === 0) return null;
    if (d < least) { least = d; best = n.name; }
  }
  return best;
}

/** The consonants a name is built on, with hard and soft ones read alike, and a "v" or "w" only at its start: a name
 *  spelt out of an Indian script ("haidarabad", "lakhanau") and its English spelling ("Hyderabad", "Lucknow") share
 *  them. */
const bones = (key: string): string => key.replace(/zh/g, 'l').replace(/ch/g, '1').replace(/ck?/g, 'k').replace(/ph/g, 'f').replace(/w/g, 'v')
  .replace(/([bdgjkpstz])h/g, '$1').replace(/d/g, 't').replace(/b/g, 'p').replace(/g/g, 'k')
  .replace(/[aeiouy]/g, '').replace(/(?!^)[hv]/g, '').replace(/(.)\1+/g, '$1');

/** The name an Indian-script word stands for, from its Latin spelling (indic.mjs), or null: of the first list that
 *  has one built on the same consonants, the nearest spelt. `lists`: names, and how many letters may differ. */
export function closestBySound(latin: string, ...lists: [Names, number][]): string | null {
  const key = nameKey(latin);
  const want = bones(key);
  if (!want) return null;
  const most = want.length > 2 ? 7 : want.length === 2 ? Math.ceil(key.length / 2) : 1; // few consonants say little
  for (const [names, allow] of lists) {
    const far = Math.min(most, allow);
    let best: string | null = null;
    let least = Infinity;
    for (const n of names) {
      if (bones(n.key) !== want) continue;
      const d = distance(key, n.key, far);
      const score = d + (key.at(-1) === n.key.at(-1) ? 0 : 0.5); // Patna, not Patan
      if (d <= far && score < least) { least = score; best = n.name; }
    }
    if (best) return best;
  }
  return null;
}
