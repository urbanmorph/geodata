// The Filter panel's column stats: the layer's static file /api-data/filter-stats/<id>.json, which every curated
// layer has (scripts/bake_filter_stats.py; the API's /schema reads the same file). Fetched when the panel opens.
// Null when there is none (a community layer): the panel then reads the parquet itself (filter-probe.ts).
import type { LayerFilterStats } from './catalog';

export async function loadBakedStats(
  layerId: string, fetchImpl: (url: string) => Promise<Response> = fetch,
): Promise<LayerFilterStats | null> {
  try {
    const r = await fetchImpl(`/api-data/filter-stats/${encodeURIComponent(layerId)}.json`);
    return r.ok ? ((await r.json()) as LayerFilterStats) : null;
  } catch {
    return null;
  }
}
