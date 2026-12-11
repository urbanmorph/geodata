// The flag for the point lookups (/api/v1/ground, /api/v1/surface and the MCP tools
// ground_at and surface_at). They are published: POINT_PROFILES = "on" in
// web/wrangler.toml and in CI (ci.yml), so production is on (since MCP 1.8.0). The
// flag stays as a switch: "off" turns them off; unset, they are on only for a local
// host (wrangler pages dev), so a deploy that forgets the variable answers 404.
// web/scripts/point-profiles.mjs is the build-time side (docs, FAQ, credits).

import { notFoundJson } from './api-not-found';

const LOCAL = new Set(['localhost', '127.0.0.1', '[::1]']);

export function pointProfilesOn(env: { POINT_PROFILES?: string } | undefined, url: URL): boolean {
  const v = env?.POINT_PROFILES;
  if (v === 'on') return true;
  if (v === 'off') return false;
  return LOCAL.has(url.hostname);
}

/** The answer an endpoint gives while the flag is off: the same 404 as any path that is not an endpoint. */
export const notPublished = notFoundJson;
