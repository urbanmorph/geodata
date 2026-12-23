// What an amount's slider says, from the shape baked with the layer's stats (build_filter_stats.py add_bins).
import type { Bins } from './filter-schema';

/** Rows at edges[i] or more. */
export const atLeast = (bins: Bins, i: number): number => bins.counts.slice(i).reduce((a, b) => a + b, 0);

/** One-tap starts for the slider: any amount, about the top half, about the top tenth. A pick that no edge comes
 *  near, or that is the same as the one before, is left out. */
export function quickPicks(bins: Bins): { label: string; i: number }[] {
  const total = atLeast(bins, 0);
  const out = [{ label: 'Any', i: 0 }];
  for (const [label, share, lo, hi] of [['Top half', 0.5, 0.35, 0.65], ['Top tenth', 0.1, 0.05, 0.16]] as const) {
    let best = -1;
    for (let i = 1; i < bins.counts.length; i++) {
      const s = atLeast(bins, i) / total;
      if (s >= lo && s <= hi && (best < 0 || Math.abs(s - share) < Math.abs(atLeast(bins, best) / total - share))) best = i;
    }
    if (best > out[out.length - 1].i) out.push({ label, i: best });
  }
  return out;
}
