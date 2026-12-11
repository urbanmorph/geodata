// Pure bbox helpers for the layer map ([west, south, east, north]). No MapLibre.
import { INDIA_BBOX } from './india-bbox';

export type Bounds = [number, number, number, number];

/** A bbox as MapLibre's [[west, south], [east, north]]. */
export function asBounds(b: Bounds): [[number, number], [number, number]] {
  return [[b[0], b[1]], [b[2], b[3]]];
}

/** A layer covering more than half of India's extent frames India itself. */
export function snapToIndiaIfLarge(bounds: Bounds): Bounds {
  const indiaArea = (INDIA_BBOX[2] - INDIA_BBOX[0]) * (INDIA_BBOX[3] - INDIA_BBOX[1]);
  const layerArea = (bounds[2] - bounds[0]) * (bounds[3] - bounds[1]);
  return layerArea / indiaArea > 0.5 ? INDIA_BBOX : bounds;
}

/** `outer` holds the whole of `inner`. */
export function containsBounds(outer: Bounds, inner: Bounds): boolean {
  return outer[0] <= inner[0] && outer[1] <= inner[1] && outer[2] >= inner[2] && outer[3] >= inner[3];
}

/** A bbox of next to no extent: a point, already framed by a fly to it. */
export function isPointSized(b: Bounds): boolean {
  return b[2] - b[0] < 1e-4 && b[3] - b[1] < 1e-4;
}
