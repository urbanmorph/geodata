// "28 within 30 km of the middle of Kodagu": how many of a layer's features lie around a place, for the map search's
// card. A circle, not the place's own outline, so the line says so.
import { fetchWithTimeout } from './util';
import { middle } from './place-search';
import type { Place } from './name-index';

const MAX_KM = 200; // the API's own limit
const MIN_KM = 5;

/** Kilometres from the middle of a box to its corner, or null when the API can't look that far (a large state). */
export function reach([w, s, e, n]: Place['bbox']): number | null {
  const [, lat] = middle([w, s, e, n]);
  const km = Math.hypot(((e - w) / 2) * 111.32 * Math.cos((lat * Math.PI) / 180), ((n - s) / 2) * 110.57);
  return km > MAX_KM ? null : Math.max(MIN_KM, Math.ceil(km));
}

export const countLine = (total: number, km: number, name: string, point: boolean, short = false): string => {
  const where = `within ${km} km of ${point ? name : `the middle of ${name}`}`;
  return total ? `This map has ${short ? 'at least ' : ''}${total.toLocaleString('en-IN')} ${where}.` : `This map has nothing ${where}.`;
};

/** The line for a place, or null when it is too large to count. */
export async function countAround(layerId: string, place: Place): Promise<string | null> {
  const km = reach(place.bbox);
  if (km === null) return null;
  const [lng, lat] = middle(place.bbox);
  const q = new URLSearchParams({ layer: layerId, lat: String(lat), lng: String(lng), radius_km: String(km), limit: '1' });
  const r = await fetchWithTimeout(`/api/v1/nearby?${q}`);
  if (!r.ok) return null;
  const { total, _approximate: short } = (await r.json()) as { total?: number; _approximate?: boolean };
  if (short && !total) return null; // a short count of none says nothing
  return typeof total === 'number' ? countLine(total, km, place.name, place.bbox[0] === place.bbox[2], short) : null;
}
