// Catch-all router for /api/collect/v1/*. A single function file keeps the
// (deep) reuse imports in one place and centralises routing + method handling.
// Route → handler mapping mirrors the spec's API table.

import type { Env } from '../../types';
import { bad, json } from '../../lib/http';
import * as h from '../../lib/handlers';
import { uploadPhoto, getPhoto } from '../../lib/photos';
import { reviewAi } from '../../lib/ai';

const CORS = {
  'access-control-allow-origin': '*',
  'access-control-allow-methods': 'GET,POST,PUT,PATCH,DELETE,OPTIONS',
  'access-control-allow-headers': 'authorization,content-type,x-client-id,x-photo-meta',
};

export const onRequest: PagesFunction<Env> = async (ctx) => {
  try {
    return await h.explainRefusal(ctx.env, ctx.request, await route(ctx));
  } catch (e) {
    // Anything a handler didn't catch: a JSON answer the app can show, not
    // the platform's bare error page (which the app can't read).
    console.error('collect api', ctx.request.method, new URL(ctx.request.url).pathname, (e as Error)?.stack || e);
    return json(500, { error: 'Something went wrong on our side. Please try again.' });
  }
};

async function route(ctx: Parameters<PagesFunction<Env>>[0]): Promise<Response> {
  const method = ctx.request.method.toUpperCase();
  if (method === 'OPTIONS') return new Response(null, { status: 204, headers: CORS });

  let segs: string[];
  try {
    segs = ((ctx.params.path as string[]) || []).map((s) => decodeURIComponent(s));
  } catch {
    return bad(400, 'bad path');
  }

  if (segs[0] !== 'v1') return bad(404, 'not found');
  const p = segs.slice(1);
  const { env, request } = ctx;
  const defer = (promise: Promise<unknown>): void => ctx.waitUntil(promise);

  // /v1/stats — public masthead counts
  if (p.length === 1 && p[0] === 'stats') {
    return method === 'GET' ? h.getStats(env, request, defer) : bad(405, 'method not allowed');
  }

  // /v1/collections
  if (p.length === 1 && p[0] === 'collections') {
    return method === 'POST' ? h.createCollection(env, request, defer) : bad(405, 'method not allowed');
  }

  // /v1/collections/:id[/records|/publish]
  if (p[0] === 'collections' && p[1]) {
    const id = p[1];
    if (p.length === 2) {
      if (method === 'GET') return h.getCollectionMeta(env, request, id);
      if (method === 'PATCH') return h.editCollection(env, request, id);
      return bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'records') {
      if (method === 'GET') return h.listRecords(env, request, id, defer);
      if (method === 'POST') return h.addRecord(env, request, id, defer);
      return bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'photos') {
      return method === 'POST' ? uploadPhoto(env, request, id, defer) : bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'fields') {
      return method === 'PATCH' ? h.editForm(env, request, id, defer) : bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'publish') {
      return method === 'POST' ? h.publish(env, request, id, defer) : bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'import') {
      return method === 'POST' ? h.importRecords(env, request, id, defer) : bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'moderate-all') {
      return method === 'POST' ? h.moderateAll(env, request, id, defer) : bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'tokens') {
      if (method === 'POST') return h.mintToken(env, request, id, defer);
      if (method === 'GET') return h.listTokens(env, request, id);
      return bad(405, 'method not allowed');
    }
    if (p.length === 4 && p[2] === 'tokens') {
      return method === 'DELETE' ? h.revokeToken(env, request, id, p[3], defer) : bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'admin-link') {
      return method === 'POST' ? h.replaceAdminLink(env, request, id, defer) : bad(405, 'method not allowed');
    }
  }

  // /v1/keyrings/:id — opt-in encrypted sync (ciphertext only)
  if (p[0] === 'keyrings' && p.length === 2) {
    if (method === 'GET') return h.getKeyring(env, request, p[1]);
    if (method === 'PUT') return h.putKeyring(env, request, p[1], defer);
    if (method === 'DELETE') return h.deleteKeyring(env, request, p[1], defer);
    return bad(405, 'method not allowed');
  }

  // /v1/photos/:id — a point's photo (public once the point is approved)
  if (p[0] === 'photos' && p.length === 2) {
    return method === 'GET' ? getPhoto(env, request, p[1]) : bad(405, 'method not allowed');
  }

  // /v1/records/:id  and  /v1/records/:id/{moderate|deidentify}
  if (p[0] === 'records' && p[1]) {
    const rid = p[1];
    if (p.length === 2) {
      if (method === 'GET') return h.getRecordForEdit(env, request, rid);
      if (method === 'PATCH') return h.editRecord(env, request, rid, defer);
      if (method === 'DELETE') return h.deleteRecordHandler(env, request, rid, defer);
      return bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'moderate') {
      return method === 'POST' ? h.moderateRecord(env, request, rid, defer) : bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'ai') {
      return method === 'POST' ? reviewAi(env, request, rid, defer) : bad(405, 'method not allowed');
    }
    if (p.length === 3 && p[2] === 'deidentify') {
      return method === 'POST' ? h.deidentifyRecordHandler(env, request, rid, defer) : bad(405, 'method not allowed');
    }
  }

  return bad(404, 'not found');
}
