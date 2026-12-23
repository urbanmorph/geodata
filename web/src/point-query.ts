// A point typed or pasted into a search box: "12.97, 77.59", "30.5294° N, 79.0832° E", 14°20'10.3"N 76°04'30.5"E, or
// a Google Maps address with the point in it. A short maps.app.goo.gl link carries none, and is not followed.
import { INDIA_BBOX } from './india-bbox';

const DECIMAL = /(-?\d{1,3}\.\d+)\s*°?\s*([ns])?\s*[,;\s]\s*(-?\d{1,3}\.\d+)\s*°?\s*([ew])?/i;
const DMS = /(\d{1,3})\s*°\s*(\d{1,2})\s*['′’]\s*(\d{1,2}(?:\.\d+)?)?\s*(?:["″”]|'')?\s*([nsew])/gi;

/** A Google Maps link's pin; the "@" in it is only the middle of the view. */
const PIN = /!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)/;

/** The point in India a search gives, or null. Longitude first is read too when only that way round is in India. */
export function pointIn(raw: string): { lat: number; lng: number } | null {
  let a: number;
  let b: number;
  const dms = [...raw.matchAll(DMS)].map((m) => Number(m[1]) + Number(m[2]) / 60 + Number(m[3] ?? 0) / 3600);
  const pin = PIN.exec(raw);
  if (pin) [a, b] = [Number(pin[1]), Number(pin[2])];
  else if (dms.length === 2) [a, b] = dms;
  else {
    const m = DECIMAL.exec(raw);
    if (!m) return null;
    [a, b] = [Number(m[1]), Number(m[3])];
  }
  const [w, s, e, n] = INDIA_BBOX;
  const inIndia = (lat: number, lng: number) => lat >= s && lat <= n && lng >= w && lng <= e;
  if (inIndia(a, b)) return { lat: a, lng: b };
  return inIndia(b, a) ? { lat: b, lng: a } : null;
}
