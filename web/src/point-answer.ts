// The home search's answer to a point ("12.97, 77.59"): the ward, village and district it is in, from the locate API.
import { fetchWithTimeout } from './util';
import { escapeHtml as esc } from '../../shared/format.mjs';
import { shareUrl } from './locate-actions';
import { pickFeatureName } from './locate-format';

type Found = { layer_id: string; level: string; feature: { properties: Record<string, unknown> } };
type LocateResponse = { results?: Record<string, Found[] | undefined> } | null;
export type Point = { lat: number; lng: number };

/** The default lookup knows no village, so that is asked beside it; either alone is still an answer. */
export async function lookUpPoint({ lat, lng }: Point): Promise<Found[]> {
  const ask = async (extra: string): Promise<Found[]> => {
    const r = await fetchWithTimeout(`/api/v1/locate?lat=${lat}&lng=${lng}${extra}`);
    if (!r.ok) throw new Error(`locate answered ${r.status}`);
    return Object.values(((await r.json()) as LocateResponse)?.results ?? {}).flatMap((x) => x ?? []);
  };
  const [main, village] = await Promise.allSettled([ask(''), ask('&layers=lgd_villages')]);
  if (main.status === 'rejected' && village.status === 'rejected') throw main.reason;
  return [main, village].flatMap((x) => (x.status === 'fulfilled' ? x.value : []));
}

const LINES: [(f: Found) => boolean, string, string?][] = [
  [(f) => /ward/.test(f.layer_id), 'Ward'],
  [(f) => f.layer_id === 'lgd_villages', 'Village', 'vilname11'],
  [(f) => f.layer_id === 'lgd_subdistricts', 'Taluka or tehsil', 'sdtname'],
  [(f) => f.layer_id === 'lgd_districts', 'District', 'dtname'],
  [(f) => f.layer_id === 'lgd_states', 'State', 'STNAME'],
];

export function pointHtml(p: Point, found: Found[]): string {
  const at = `${p.lat.toFixed(4)}, ${p.lng.toFixed(4)}`;
  const lines = LINES.flatMap(([is, label, column]) => {
    const f = found.find(is);
    const name = f && String((column && f.feature.properties[column]) || pickFeatureName(f.feature.properties) || '').trim();
    return f && name ? [{ f, label, name }] : [];
  });
  if (!lines.length) return `<p class="ward-answer__title">No ward, village or district of ours covers <strong>${at}</strong></p>`;
  return `<p class="ward-answer__title">${esc(lines[0].label)}: <strong>${esc(lines[0].name)}</strong></p>` +
    `<p class="ward-answer__meta">${lines.slice(1).map((l) => `${esc(l.label)}: ${esc(l.name)}`).join('<br>')}</p>` +
    `<a class="btn btn--fill ward-answer__go" href="${esc(shareUrl('', lines[0].f.layer_id, p.lat, p.lng))}">View map</a>`;
}
