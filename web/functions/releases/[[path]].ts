// GET /releases/… — see lib/releases.ts for what each path serves.
import { releaseRoute, sumsList, latestCode, loadReleaseIndex, RELEASE_CODE, type ReleaseIndex } from '../lib/releases';
import { json, logFailure } from '../lib/http';
import { notFoundResponse } from '../lib/not-found';
import { fetchAsset, isSpaFallback, loadCatalog } from '../lib/catalog-loader';

type Params = { path: string[] };
type Env = { ASSETS: { fetch: (req: Request) => Promise<Response> } };
type Ctx = Parameters<PagesFunction<Env, keyof Params>>[0];

/** Whether a catalog layer has this id (w3id.org/bharatlas/<layer-id> is every layer's stable address). */
const isLayer = async (ctx: Ctx, id: string): Promise<boolean> =>
  (await loadCatalog(ctx).catch(logFailure('release catalog load', null)))?.layers.some((l) => l.id === id) ?? false;

// A layer with no dated release yet: its address leads to the layer (short-lived: a release may be cut).
const toLayer = (id: string) =>
  new Response(null, { status: 302, headers: { location: `/view/${id}`, 'cache-control': 'public, max-age=300' } });

const released = (index: ReleaseIndex | null, code: string): boolean =>
  Array.isArray(index?.releases) && (index.releases as Array<{ code?: string }>).some((r) => r.code === code);

export const onRequestGet: PagesFunction<Env, keyof Params> = async (ctx) => {
  const route = releaseRoute(((ctx.params.path as string[]) || []).filter(Boolean));
  if (route.kind === 'page') {
    if (route.dataset && !latestCode((await loadReleaseIndex(ctx)) || {}, route.dataset)) {
      if (await isLayer(ctx, route.dataset)) return toLayer(route.dataset);
      return notFoundResponse(ctx, { title: 'No such release', message: `bharatlas has no releases of "${route.dataset}".`,
        extra: '<p><a href="/releases">All releases</a></p>' });
    }
    return ctx.next();   // dist/releases.html or dist/releases/<dataset>.html
  }
  if (route.kind === 'latest') {
    const code = latestCode((await loadReleaseIndex(ctx)) || {}, route.dataset);
    if (!code) return !route.file && await isLayer(ctx, route.dataset) ? toLayer(route.dataset) : notFound();
    // short-lived: the newest release changes when one is cut
    return new Response(null, { status: 302, headers: {
      location: `/releases/${code}${route.file ? `/${route.file}` : ''}`, 'cache-control': 'public, max-age=300' } });
  }
  if (route.kind === 'static') {
    const asset = await ctx.next();
    if (!asset.ok || isSpaFallback(asset)) return notFound();
    const headers = new Headers(asset.headers);
    for (const [k, v] of Object.entries(route.headers)) headers.set(k, v);
    return new Response(asset.body, { status: asset.status, headers });
  }
  if (route.kind === 'data') {
    // Only files the release lists go to R2, so a wrong code or name is a 404 here, not a bounce to R2's 404.
    const sums = await fetchAsset(ctx, route.sums);
    if (!sums.ok || isSpaFallback(sums) || !sumsList(await sums.text(), route.file)) return notFound();
    return new Response(null, { status: 302, headers: { location: route.location, 'cache-control': 'public, max-age=3600' } });
  }
  if (route.kind === 'redirect') {
    const code = (ctx.params.path as string[])[0];
    if (RELEASE_CODE.test(code) && !released(await loadReleaseIndex(ctx), code)) return noSuchCode(ctx, code);
    return new Response(null, { status: route.status, headers: { location: route.location, 'cache-control': 'public, max-age=3600' } });
  }
  return notFound();
};

/** A dated code that was never cut: say so, and lead to the layer when it is one. */
async function noSuchCode(ctx: Ctx, code: string): Promise<Response> {
  const id = code.slice('bharatlas-'.length, -'-YYYY.MM'.length);
  const layer = await isLayer(ctx, id);
  return notFoundResponse(ctx, {
    title: 'No such release',
    message: `bharatlas has no release ${code}.`,
    extra: layer
      ? `<p>The layer has no dated release for that month. <a href="/view/${id}">Open the layer</a>; its address that always works is <a href="/releases/${id}">/releases/${id}</a> (w3id.org/bharatlas/${id}).</p>`
      : '<p><a href="/releases">All releases</a></p>',
  });
}

const notFound = () => json(404, { error: 'No such release or file', status: 404 });

// HEAD gets the same answer (the runtime drops the body), so link checkers see the redirect or the 404,
// not the site's single-page-app fallback.
export const onRequestHead = onRequestGet;
