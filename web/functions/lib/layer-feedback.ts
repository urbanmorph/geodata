// "Useful" and "Report a problem" on every layer (migration 0024): users, not bharatlas, judge the layers.
//   layer_votes      one useful vote per person (stable IP hash) per layer; vote 0 takes it back.
//   layer_requests   a problem report is a row of kind 'problem' (the ops queue lists it with the requests),
//                    with layer_id, an optional pin (lat, lng) and an optional email for the reply.
// A layer is a catalog id, or c_<submission id> for an accepted community layer (baked or not), so a
// community layer has one count whether it is voted on from /c/<id> or from its map.
import { bumpWindow } from '../../../shared/rate-window';
import { loadCatalog, type AssetCtx } from './catalog-loader';
import { acceptedSubmission } from './submissions';
import { EMAIL, ipHashStable, submitterSalt } from './submit-helpers';

type RunnableD1 = Pick<D1Database, 'prepare'>;

export type Channel = 'web' | 'mcp';
export type Feedback = { useful: number; myVote: 0 | 1; problems_open: number };

/** A catalog id (lower case, digits, _) or c_ and a community submission id. */
const LAYER_ID = /^(?:[a-z0-9_]{1,80}|c_[A-Za-z0-9_-]{8,16})$/;
export const COMMUNITY_PREFIX = 'c_';

/** Whether `id` names a layer someone can judge: one in the catalog, or an accepted community submission. */
export async function layerExists(ctx: AssetCtx & { env: { DB: RunnableD1 } }, id: string): Promise<boolean> {
  if (!LAYER_ID.test(id)) return false;
  const catalog = await loadCatalog(ctx);
  if (catalog.layers.some((l) => l.id === id)) return true;
  return id.startsWith(COMMUNITY_PREFIX) && !!(await acceptedSubmission(ctx.env.DB, id.slice(COMMUNITY_PREFIX.length)));
}

/** The layer's useful count, this person's vote and its open (status 'new') problem reports: one statement. */
export async function layerFeedback(db: RunnableD1, layerId: string, ipHash: string): Promise<Feedback> {
  const r = await db.prepare(
    `SELECT (SELECT COUNT(*) FROM layer_votes WHERE layer_id = ?1) AS useful,
            EXISTS (SELECT 1 FROM layer_votes WHERE layer_id = ?1 AND ip_hash = ?2) AS mine,
            (SELECT COUNT(*) FROM layer_requests WHERE layer_id = ?1 AND kind = 'problem' AND status = 'new') AS problems_open`,
  ).bind(layerId, ipHash).first<{ useful: number; mine: number; problems_open: number }>();
  return { useful: Number(r?.useful ?? 0), myVote: r?.mine ? 1 : 0, problems_open: Number(r?.problems_open ?? 0) };
}

/** Records (1) or takes back (0) this person's useful vote. */
export async function recordLayerVote(
  db: RunnableD1, layerId: string, ipHash: string, vote: 0 | 1, channel: Channel, now = new Date(),
): Promise<void> {
  if (vote === 0) {
    await db.prepare('DELETE FROM layer_votes WHERE layer_id = ? AND ip_hash = ?').bind(layerId, ipHash).run();
  } else {
    await db.prepare('INSERT OR IGNORE INTO layer_votes (layer_id, ip_hash, created_at, channel) VALUES (?, ?, ?, ?)')
      .bind(layerId, ipHash, now.toISOString(), channel).run();
  }
}

/** Useful votes per layer, for every layer with at least one (the community grid's live counts). */
export async function usefulCounts(db: RunnableD1, prefix = ''): Promise<Map<string, number>> {
  const rows = await db.prepare(
    `SELECT layer_id, COUNT(*) AS n FROM layer_votes WHERE substr(layer_id, 1, ?) = ? GROUP BY layer_id`,
  ).bind(prefix.length, prefix).all<{ layer_id: string; n: number }>();
  return new Map((rows.results ?? []).map((r) => [r.layer_id, Number(r.n) || 0]));
}

export const PROBLEM_MAX = 2000;
const EMAIL_MAX = 200;
export type Problem = { what: string; email: string; lat: number | null; lng: number | null };
type Field = 'what' | 'email' | 'lat';

const str = (v: unknown) => (typeof v === 'string' ? v.trim() : '');
const finite = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/** A problem report's fields, trimmed and checked, or the first field that is wrong. The pin is optional, but
 *  both or neither of lat and lng. */
export function validateProblem(body: Record<string, unknown>):
  { ok: true; value: Problem } | { ok: false; field: Field; error: string } {
  const what = str(body.what);
  if (!what) return { ok: false, field: 'what', error: "say what's wrong" };
  if (what.length > PROBLEM_MAX) return { ok: false, field: 'what', error: `keep it under ${PROBLEM_MAX} characters` };
  const email = str(body.email);
  if (email && (email.length > EMAIL_MAX || !EMAIL.test(email))) return { ok: false, field: 'email', error: 'check the email address' };
  const { lat, lng } = body;
  const none = lat == null && lng == null;
  if (!none && !(finite(lat) && finite(lng) && Math.abs(lat) <= 90 && Math.abs(lng) <= 180)) {
    return { ok: false, field: 'lat', error: 'the pin is not a point on the map' };
  }
  return { ok: true, value: { what, email, lat: none ? null : (lat as number), lng: none ? null : (lng as number) } };
}

/** Saves a problem report; its reference (req_…), shown to the sender. */
export async function saveProblem(
  db: RunnableD1, layerId: string, p: Problem, channel: Channel, ipHash: string, reference: string, now = new Date(),
): Promise<void> {
  await db.prepare(
    `INSERT INTO layer_requests (id, created_at, kind, layer_id, what, email, lat, lng, channel, ip_hash)
     VALUES (?, ?, 'problem', ?, ?, ?, ?, ?, ?, ?)`,
  ).bind(reference, now.toISOString(), layerId, p.what, p.email, p.lat, p.lng, channel, ipHash).run();
}

// Votes: 60 an hour and 300 a day per person, on their own rate_limits key (a vote never uses up the
// allowance for submissions and messages). The MCP: 10 an hour and 30 a day per client, votes and problems
// together. It needs no Turnstile (an assistant cannot solve one), so it is tighter; and the hosted /mcp
// reaches us from the assistant's servers, so many people can share one client address.
const LIMITS = {
  vote: { hour: 60, day: 300 },
  mcp: { hour: 10, day: 30 },
} as const;

/** One step on the key's hourly and daily allowance; false when either is used up. */
export async function feedbackAllowed(db: RunnableD1, kind: keyof typeof LIMITS, ipHash: string, now = Date.now()): Promise<boolean> {
  const key = `${kind}:${ipHash}`;
  return (await bumpWindow(db, key, 'hour', LIMITS[kind].hour, now)) && (await bumpWindow(db, key, 'day', LIMITS[kind].day, now));
}

type VoteCtx = { request: Request; env: { DB: RunnableD1; IP_SALT?: string } };

/** The layer's feedback as this person (stable IP hash) sees it. */
export async function feedbackFor(ctx: VoteCtx, layerId: string): Promise<Feedback> {
  return layerFeedback(ctx.env.DB, layerId, await ipHashStable(ctx.request, submitterSalt(ctx.env)));
}

/** A "Useful" vote (1) or its taking back (0) from this person, held to the channel's
 *  allowance (the MCP's is tighter): the fresh tally, or null when the allowance is used up.
 *  The one vote path of /api/layer-feedback and /api/c/<id>/rate. */
export async function castVote(ctx: VoteCtx, layerId: string, vote: 0 | 1, channel: Channel): Promise<Feedback | null> {
  const ipHash = await ipHashStable(ctx.request, submitterSalt(ctx.env));
  if (!(await feedbackAllowed(ctx.env.DB, channel === 'mcp' ? 'mcp' : 'vote', ipHash))) return null;
  await recordLayerVote(ctx.env.DB, layerId, ipHash, vote, channel);
  return layerFeedback(ctx.env.DB, layerId, ipHash);
}
