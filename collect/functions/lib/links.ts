// A map's links: mint, list, turn off, replace the admin link, and say why a
// turned-off link is refused.

import type { Env } from '../types';
import { bad, json, readJson, TooLarge } from './http';
import { generateToken, tokenPrefix, hashToken, firstVerified } from './tokens';
import { bearer, linkFor, permissionFor, atLeast, isAdmin, adminMap } from './auth';
import * as db from './db';
import { mapUrl } from '../../src/map-path';
import { TOKEN_PREFIX } from '../../../shared/token-scope.mjs';
import { loggedWrite, WRITE_FAILED, type AttemptNote, type Defer } from './handler-kit';

// ---- POST /collections/:id/tokens ------------------------------------------
// Mint a fresh edit or view link (admin only). The originals are hash-only and
// can't be re-shown, so "share another collect link" = mint a new one. An
// unlabelled request may pass `reuse`: a link token the caller already holds.
// If it is an active unnamed link of the wanted kind on this map, it comes back
// as is, so opening the Share tab doesn't add a new link every visit.

export function mintToken(env: Env, req: Request, id: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'mint_link', id, WRITE_FAILED, (note) => mint(env, req, id, note));
}

async function mint(env: Env, req: Request, id: string, note: AttemptNote): Promise<Response> {
  const c = await adminMap(env, req, id);
  if (c instanceof Response) return c;

  const body = await readJson(req);
  if (body instanceof TooLarge) return bad(413, body.error);
  const want = body?.permission;
  if (want !== 'edit' && want !== 'view') return bad(400, 'permission must be edit or view');
  // Optional name for the link ("Ward 12 team"), so the admin can tell links
  // apart, see what each added, and revoke one. Absent = unlabelled (as before).
  let label: string | null = null;
  if (body?.label !== undefined && body?.label !== null) {
    if (typeof body.label !== 'string') return bad(400, 'label must be text');
    label = body.label.trim() || null;
    if (label && label.length > LINK_LABEL_MAX) return bad(400, `label must be at most ${LINK_LABEL_MAX} characters`);
  }

  const origin = new URL(req.url).origin;
  const linkUrl = (token: string): string => mapUrl(origin, id, want, token);
  if (!label && typeof body?.reuse === 'string') {
    const held = await linkFor(env.DB, id, body.reuse);
    const row = held?.permission === want ? await db.getLink(env.DB, id, held.id) : null;
    if (row && !row.label) {
      note({ detail: `${want} link ${row.id} (reused)` });
      return json(200, { permission: want, token: body.reuse, link: linkUrl(body.reuse), id: row.id, label: null });
    }
  }

  const token = generateToken(want);
  const linkId = await db.addCollectionToken(env.DB, {
    collectionId: id,
    prefix: tokenPrefix(token),
    hash: await hashToken(token),
    permission: want,
    label,
  });
  note({ detail: `${want} link ${linkId}${label ? ' (named)' : ''}` });
  return json(200, { permission: want, token, link: linkUrl(token), id: linkId, label });
}

const LINK_LABEL_MAX = 60;

// ---- POST /collections/:id/admin-link -----------------------------------------
// Admin: replace the admin link (it leaked, or a device holding it is gone). A
// new admin link is minted and every older one for this map stops working.
// `new_token` (optional): the new link's token, made and kept by the owner's
// device before it asks. The old link stops at once and only hashes are stored,
// so without it a lost reply would leave nobody with a working link; with it,
// the same call sent again gets the same answer (holding it is the proof).

const ADMIN_TOKEN = new RegExp(`^${TOKEN_PREFIX.admin}_[A-Za-z0-9_-]{32}$`);

export function replaceAdminLink(env: Env, req: Request, id: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'replace_admin_link', id, WRITE_FAILED, async () => {
    const wanted = (await readJson(req) as { new_token?: unknown } | null)?.new_token;
    const done = (token: string) => json(200, { permission: 'admin', token, link: mapUrl(new URL(req.url).origin, id, 'admin', token) });
    if (wanted !== undefined && !(typeof wanted === 'string' && ADMIN_TOKEN.test(wanted))) return bad(400, 'new_token must be adm_ and 32 letters, digits, - or _');
    if (wanted && wanted === bearer(req)) return bad(400, 'new_token must not be the link in use');
    const isOn = async () => !!wanted && atLeast(await permissionFor(env.DB, id, wanted), 'admin');
    // The same request sent twice at once: the other one may have just put the new link on.
    const refused = async () => (await isOn() ? done(wanted!) : bad(401, 'unauthorised'));
    if (await isOn()) return done(wanted!);
    const by = await linkFor(env.DB, id, bearer(req));
    if (by?.permission !== 'admin') return refused();
    const token = wanted ?? generateToken('admin');
    if (!(await db.swapAdminToken(env.DB, id, by.id, tokenPrefix(token), await hashToken(token)))) return refused();
    return done(token);
  });
}

// A refused call made with a link that was turned off (or an admin link that
// was replaced) says so in plain words; any other 401 stays a bare refusal.
export async function explainRefusal(env: Env, req: Request, res: Response): Promise<Response> {
  const token = bearer(req);
  if (res.status !== 401 || !token) return res;
  const r = await firstVerified(token, await db.retiredTokens(env.DB, tokenPrefix(token)), (x) => x.token_hash);
  if (!r) return res;
  return bad(401, r.permission === 'admin' ? 'this admin link was replaced or turned off' : 'this link was turned off by the map owner');
}

// ---- GET /collections/:id/tokens --------------------------------------------
// Admin: every link with its label, state and how many records it added. The
// token itself is hash-only and never returned here.

export async function listTokens(env: Env, req: Request, id: string): Promise<Response> {
  if (!(await isAdmin(env, req, id))) return bad(401, 'unauthorised');
  const rows = await db.listLinks(env.DB, id);
  return json(200, {
    links: rows.map((r) => ({
      id: r.id, permission: r.permission, label: r.label, active: !!r.is_active, created_at: r.created_at, records: r.records,
    })),
  });
}

// ---- DELETE /collections/:id/tokens/:tokenId ---------------------------------
// Admin: turn one collect/view link off. Its records stay. Admin links can't be
// revoked here (the caller would lock themselves out).

export function revokeToken(env: Env, req: Request, id: string, tokenId: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'revoke_link', id, WRITE_FAILED, async (note) => {
    if (!(await isAdmin(env, req, id))) return bad(401, 'unauthorised');
    const link = await db.getLink(env.DB, id, tokenId);
    if (!link) return bad(404, 'not found');
    note({ detail: `${link.permission} link ${link.id}` });
    if (link.permission === 'admin') return bad(400, 'admin links cannot be revoked');
    await db.deactivateLink(env.DB, id, tokenId);
    return json(200, { id: tokenId, active: false });
  });
}
