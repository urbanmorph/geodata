// The /c/<id>[/admin|/view] app: a full-bleed map with a fixed crosshair for
// pin-drop, an "Use my location" button (geolocation called synchronously in the
// tap handler), a bottom-sheet form generated from the collection's schema, and
// — for admin — a review queue + publish. Mobile-first.
// This module boots it and routes to the screens (capture, manage, view, the
// record editor), which live in their own modules.
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { buildBaseStyle, getStoredBasemap, normalizeBasemap, INDIA_CENTER } from './basemap';
import { parseCtx, api, apiJson, jsonWithOfflineCopy, loadErrorText, type Ctx } from './api';
import { sendWhenOnline, OUTBOX_CHANGED, type OutboxChange } from './send-queue';
import { escapeHtml, plural } from './util';
import { toast } from './toast';
import { wireLocate } from './geo/locate-button';
import { currentTilesUrl } from './geo/catalog';
import { linkProblemHtml, isLinkProblem } from './link-problem';
import { rememberMap, pendingAdminToken, keepNewAdminLink } from './maps-store';
import { startAutoSync } from './syncing';
import { manageSheet } from './admin/manage';
import { invalidateReview, syncReviewLayer } from './admin/review';
import { type Meta, S, app } from './app-state';
import { captureSheet, renderOutbox, resetDraw, settlePins, setupDrawLayers, showQueued } from './capture/capture-ui';
import { easeToFix, installBasemapSwitcher, loadRecords, mountMap, watchBasemapConnection } from './map-view';
import { recordEditor } from './record-editor';
import { installSheetMetrics, safetyFooter, sheetHtml } from './sheet';
import './register-sw';

// The map screen is an app surface: a pinch zooms the map, never the page. iPad
// Safari sends its own pinch (gesture*) events and zooms the page even over the
// map; MapLibre uses touch events, so cancelling these leaves map pinch working.
// (Page pinch is also off via touch-action in styles.css; the home and form
// pages stay zoomable.)
for (const t of ['gesturestart', 'gesturechange', 'gestureend']) {
  document.addEventListener(t, (e) => { if (document.querySelector('#app > .map')) e.preventDefault(); }, { passive: false });
}

window.addEventListener(OUTBOX_CHANGED, (e) => {
  const change = (e as CustomEvent<OutboxChange>).detail;
  if (change.sent.length) invalidateReview(); // queued points reached the server
  settlePins(change);
  void renderOutbox();
});

async function boot(): Promise<void> {
  S.ctx = parseCtx()!;
  // Saved on each online load, so a map opened once with signal opens without it.
  const loaded = await jsonWithOfflineCopy<Meta>(`collect:meta:${S.ctx.id}`, () => api(`/collections/${S.ctx.id}`, S.ctx.token), localStorage);
  S.meta = loaded.data;
  if (loaded.offline) toast("You're offline. New points are kept on this phone and sent when you're back online.");
  const isView = S.ctx.mode === 'view';
  const isAdmin = S.ctx.mode === 'admin';
  // Autosave to "Your maps" so a shared collect/view link is one tap to reopen.
  rememberMap(S.ctx.id, S.meta.name, isAdmin ? 'owner' : isView ? 'view' : 'collect', location.href);

  app.innerHTML = `
    <div class="topbar">
      <a href="/" aria-label="Back to start">←</a><span>${escapeHtml(S.meta.name)}</span>
      <span class="muted" style="margin-left:auto">${isAdmin ? 'admin' : isView ? 'view' : ''}</span>
    </div>
    <div class="map">
      <div id="map"></div>
      <div class="crosshair" aria-hidden="true" ${isView ? 'style="display:none"' : ''}></div>
      <div class="map-loading" id="maploading"><span class="spinner"></span> Loading map…</div>
      ${isView ? '' : '<button class="locate" id="locate" aria-label="Use my location">◎</button>'}
      <button class="locate" id="basemapbtn" aria-label="Base map" title="Base map" aria-expanded="false" aria-controls="basemapmenu" style="left:12px;top:12px;right:auto;bottom:auto">◱</button>
      <div class="basemap-menu" id="basemapmenu" role="group" aria-label="Base map" hidden></div>
      ${S.meta.schema.reference_layer ? '<button class="locate" id="reftoggle" aria-label="Reference layer" title="Reference layer" aria-pressed="true" style="left:12px;top:66px;right:auto;bottom:auto">◪</button>' : ''}
      ${isAdmin ? `<button class="locate" id="manage" aria-label="Manage map${S.meta.counts.pending ? `, ${S.meta.counts.pending} pending review` : ''}" style="left:12px;right:auto;bottom:76px;width:auto;padding:0 14px">⚙${S.meta.counts.pending ? ` ${S.meta.counts.pending}` : ''}</button>` : ''}
    </div>
    <div id="panel"></div>`;
  installSheetMetrics();

  const initialBasemap = getStoredBasemap() ?? normalizeBasemap(S.meta.schema.basemap);
  S.map = mountMap(buildBaseStyle(initialBasemap), INDIA_CENTER, 4);
  S.map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
  installBasemapSwitcher(initialBasemap);
  watchBasemapConnection();
  const allowsShapes = resetDraw(S.meta.schema.geometry);
  const reftoggle = document.getElementById('reftoggle') as HTMLButtonElement | null;
  const refShown = () => reftoggle?.getAttribute('aria-pressed') !== 'false';
  S.map.on('load', () => {
    if (!isView && allowsShapes) setupDrawLayers();
    // Loaded only when the form has a reference layer (it pulls in pmtiles).
    const ref = S.meta.schema.reference_layer;
    if (ref) {
      void Promise.all([import('./geo/reference'), currentTilesUrl(ref)]).then(async ([r, url]) => {
        await r.addReferenceOverlay(S.map, url);
        r.setReferenceVisible(S.map, refShown());   // switched off while it was loading
      }).catch(() => {});
    }
    if (isAdmin) syncReviewLayer();   // admin: the clickable, status-coloured review layer (driven by the list)
    else void loadRecords();          // view / collect: published points as context
    if (!isView) void showQueued();   // points kept on this phone, not sent yet
  });

  if (reftoggle) reftoggle.onclick = () => {
    const on = !refShown();
    reftoggle.setAttribute('aria-pressed', String(on));
    reftoggle.style.opacity = on ? '1' : '0.55';
    void import('./geo/reference').then((r) => r.setReferenceVisible(S.map, on));
  };

  if (!isView) {
    wireLocate(document.getElementById('locate') as HTMLButtonElement, easeToFix);
    if (isAdmin) {
      // Admin lands on Manage (review + CRUD + publish); the ⚙ button returns here.
      (document.getElementById('manage') as HTMLButtonElement).onclick = () => void manageSheet();
      void manageSheet(false); // on load, focus stays at the top of the page
    } else {
      captureSheet();
    }
  }
  if (isView) viewPanel();
}

function viewPanel(): void {
  const panel = document.getElementById('panel')!;
  const n = S.meta.counts.published;
  panel.innerHTML = sheetHtml(`
    <strong>${escapeHtml(S.meta.name)}</strong>
    ${S.meta.purpose ? `<p class="hint">${escapeHtml(S.meta.purpose)}</p>` : ''}
    <p class="hint">${n ? `${plural(n, 'point')} on the map.` : 'No points published yet.'}</p>
    ${safetyFooter()}`);
}

startAutoSync(); // if this device turned sync on, saved links follow it to the others
sendWhenOnline(); // points kept on this phone go as soon as there's signal
const initCtx = parseCtx();

/** The admin link was replaced but its reply never came: this device kept the
 *  new link. True once it is in use, in the address and in "Your maps". */
async function useKeptAdminLink(ctx: Ctx): Promise<boolean> {
  const next = pendingAdminToken(ctx.id, ctx.token);
  if (!next) return false;
  await apiJson(`/collections/${ctx.id}`, next);
  keepNewAdminLink(location.origin, ctx.id, ctx.token, next);
  history.replaceState(null, '', `#${next}`);
  S.ctx = { ...ctx, token: next };
  return true;
}
if (!initCtx?.token) {
  app.innerHTML = linkProblemHtml();
} else {
  S.ctx = initCtx;
  app.innerHTML = `<div class="pad center"><span class="spinner"></span><p class="hint">Loading…</p></div>`;
  const open = () => (initCtx.mode === 'record' ? recordEditor() : boot());
  open().catch(async (e) => {
    if (!isLinkProblem(e) || !(await useKeptAdminLink(initCtx))) throw e;
    await open();
  }).catch((e) => {
    app.innerHTML = isLinkProblem(e)
      ? linkProblemHtml()
      : `<div class="pad"><h1>Couldn't open this map</h1><p class="warn">${escapeHtml(loadErrorText(e))}</p></div>`;
  });
}
