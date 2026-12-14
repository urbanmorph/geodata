// Capture on the /c/<id> map: place a point, or draw a line or area (on the map,
// by walking it, or corner by corner with the GPS), then fill in its details;
// "just photos" maps add a point per photo. Points kept on this phone (the
// outbox) show as grey pins until they are sent.
import maplibregl from 'maplibre-gl';
import { savePoint, queuedFor, discardQueued, sendInBackground, type Saved, type OutboxChange } from '../send-queue';
import { validateRecordProperties } from '../schema/validate-record';
import { orderedModes, drawGeometry, type GeomMode, type Coord } from '../geo/draw';
import { focusSheet, SHEET_TITLE } from '../sheet-focus';
import { escapeHtml, plural } from '../util';
import { toast } from '../toast';
import { fieldsHtml, setPressed, wireChips, readAnswers } from '../form-fields';
import { recordLabel } from '../maps-store';
import { loadContributorName, saveContributorName } from '../contributor-name';
import { modeOf, photoFields } from '../schema/modes';
import { isInIndia } from '../geo/bounds';
import { metresBetween, ringArea, lineLength, formatArea, formatLength, simplify } from '../geo/measure';
import { createTrace, averageFix, type Trace, type Fix } from './trace';
import { saveWalk, loadWalk, clearWalk } from './walk-store';
import { keepScreenOn, watchFixes } from './gps';
import { preparePhoto } from '../photos/prepare';
import { type PhotoItem } from '../photos/widget';
import { newClientId, stuckReason } from '../outbox';
import { ACCENT, NOUN, S, cap } from '../app-state';
import { addRecordShape, addShapeLayers, crosshairLngLat, crosshairScreenOffset, marker } from '../map-view';
import { mountPhotoFields, sheetHtml } from '../sheet';
import { visibleFields } from '../schema/hidden';

// Draw state (Phase 4). Points use the map centre; lines/polygons collect
// vertices by panning the crosshair and tapping "+ vertex".

let drawMode: GeomMode = 'point';
let verts: Coord[] = [];
let drawReady = false;
let allowsShapes = false; // collection declares line/polygon → draw layers are worth adding

const emptyFC = (): GeoJSON.FeatureCollection => ({ type: 'FeatureCollection', features: [] });

// Add the in-progress draw source + layers once the style is up (only needed
// for line/polygon collections — points-only stays light).
/** A new map screen: nothing drawn yet. Whether the map takes lines or areas
 *  (then the draw layers are worth adding once the style loads). */
export function resetDraw(geometry: string[]): boolean {
  drawReady = false;
  verts = [];
  allowsShapes = orderedModes(geometry).some((m) => m !== 'point');
  return allowsShapes;
}

/** Leaving capture (for Manage): stop any walk or corner and drop the handles. */
export function leaveCapture(): void {
  stopRecording();
  trace = null;
  clearVertexMarkers();
}

export function setupDrawLayers(): void {
  if (drawReady || !allowsShapes || !S.map.isStyleLoaded()) return;
  S.map.addSource('draw', { type: 'geojson', data: emptyFC() });
  addShapeLayers('draw', { 'fill-color': ACCENT, 'fill-opacity': 0.15 }, { 'line-color': ACCENT, 'line-width': 2.5 });
  S.map.addLayer({ id: 'draw-vert', type: 'circle', source: 'draw', filter: ['==', '$type', 'Point'], paint: { 'circle-radius': 5, 'circle-color': '#fff', 'circle-stroke-color': ACCENT, 'circle-stroke-width': 2 } });
  drawReady = true;
}

function redrawDraw(): void {
  if (!drawReady) { setupDrawLayers(); if (!drawReady) return; }
  const features: GeoJSON.Feature[] = verts.map((v) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: v }, properties: {} }));
  if (drawMode === 'polygon' && verts.length >= 3) {
    features.push({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [[...verts, verts[0]]] }, properties: {} });
  } else if (verts.length >= 2) {
    features.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: verts }, properties: {} });
  }
  (S.map.getSource('draw') as maplibregl.GeoJSONSource | undefined)?.setData({ type: 'FeatureCollection', features });
}

const PENDING = '#9ca3af'; // grey: kept on this phone, not sent yet
const pendingPins = new Map<string, maplibregl.Marker>(); // client_id → its grey pin

// A point (or shape) on the map; a queued point gets a grey pin until it's sent.
export function pin(geometry: GeoJSON.Geometry, queuedAs?: string): void {
  if (geometry.type !== 'Point' || !queuedAs) return addRecordShape(geometry);
  const m = marker(geometry.coordinates, PENDING);
  if (m) pendingPins.set(queuedAs, m);
}

export async function showQueued(): Promise<void> {
  for (const p of await queuedFor(S.ctx.id)) pin(p.geometry, p.client_id);
}

// Sent: its grey pin turns into a normal one. Discarded: the pin goes. A point
// saved on this screen also says how its send went (Save answers before it).
export function settlePins({ sent, refused, discarded }: OutboxChange): void {
  for (const { client_id, error } of refused) {
    if (!sending.delete(client_id)) continue;
    toast(`Couldn't send: ${error}. It's kept under the map, where you can discard it.`, 'error');
    if (lastQueued === client_id) lastAdded = `<span class="warn">Couldn't send: ${escapeHtml(error)}.</span>`;
  }
  for (const { client_id, link } of sent) {
    const said = sending.get(client_id);
    if (said !== undefined) { sending.delete(client_id); toast(said); }
    if (lastQueued === client_id) lastAdded = `✓ Sent. <a href="${escapeHtml(link)}">edit it</a>`;
    const grey = pendingPins.get(client_id);
    if (!grey) continue;
    pendingPins.delete(client_id);
    const { lng, lat } = grey.getLngLat();
    grey.remove();
    // In admin the status-coloured review layer owns the on-map display (it reloads
    // once points are sent); a plain pin here would double it. Contributors get the pin.
    if (S.ctx.mode !== 'admin') addRecordShape({ type: 'Point', coordinates: [lng, lat] });
  }
  for (const id of discarded) {
    pendingPins.get(id)?.remove();
    pendingPins.delete(id);
  }
  const last = document.getElementById('lastadded');
  if (last) last.innerHTML = lastAdded;
}

// "3 waiting to send" under the capture bar, and any point the server refused
// for good, with its reason and a way to discard it.
export async function renderOutbox(): Promise<void> {
  const box = document.getElementById('outbox');
  if (!box) return;
  const queued = await queuedFor(S.ctx.id);
  const waiting = queued.filter((p) => !p.error).length;
  const refused = queued.filter((p) => p.error);
  const why = stuckReason(queued) ?? "They go when you're back online.";
  box.innerHTML = `${waiting ? `<p class="hint">⏳ ${waiting} waiting to send. ${escapeHtml(why)} <button type="button" class="ghost" id="sendnow">Send now</button></p>` : ''}
    ${refused.map((p) => `<p class="warn">Couldn't send "${escapeHtml(p.label)}": ${escapeHtml(p.error!)}. <button type="button" class="ghost" data-discard="${p.client_id}">Discard</button></p>`).join('')}`;
  const now = box.querySelector<HTMLButtonElement>('#sendnow');
  if (now) now.onclick = () => { now.disabled = true; sendInBackground(); };
  box.querySelectorAll<HTMLButtonElement>('[data-discard]').forEach((b) => { b.onclick = () => void discardQueued(b.dataset.discard!); });
}

const CAP_HELP: Record<GeomMode, string> = {
  point: 'Move the map so the crosshair sits on the spot.',
  line: 'Pan the map so the crosshair sits on a point, then tap "Add point here". Repeat along the line.',
  polygon: 'Pan the map so the crosshair sits on a corner, then tap "Add point here", going around the area.',
};


let lastAdded = '';
let lastQueued = ''; // client_id of the last point saved, to say when it's sent
// Points saved on this screen whose send is still to be told: client_id → what to say once sent.
const sending = new Map<string, string>();

/** Save has answered (the point is on the phone): show it as a grey pin, say
 *  it is being sent, and remember what to say once it is. */
function kept(geometry: GeoJSON.Geometry, clientId: string, onSent: string): void {
  pin(geometry, clientId);
  lastQueued = clientId;
  sending.set(clientId, onSent);
  toast("Saved on this phone ✓ Sending… (it waits here if there's no signal)");
}

// A route or an area is marked one of three ways: panning the crosshair to each
// corner ("On the map"), walking it with the GPS on, or standing at each corner
// while the GPS settles. Corners can then be dragged against the satellite view.
type DrawHow = 'map' | 'walk' | 'corners';
let drawHow: DrawHow = 'map';
let trace: Trace | null = null;           // a walk being recorded
let stopGps: (() => void) | null = null;  // ends the GPS watch + screen lock of a walk or corner
let cornerTimer: ReturnType<typeof setInterval> | undefined;
let cornerLeft = 0;
let lastFix: Fix | null = null;
let vertexMarkers: maplibregl.Marker[] = [];
const CORNER_SECONDS = 5;

const HOW_LABEL: Record<'line' | 'polygon', Record<DrawHow, string>> = {
  line: { map: 'On the map', walk: 'Walk along it', corners: 'Stand at each turn' },
  polygon: { map: 'On the map', walk: 'Walk around it', corners: 'Stand at each corner' },
};
const HOW_HELP: Record<'walk' | 'corners', Record<'line' | 'polygon', string>> = {
  walk: {
    line: 'Tap Start and walk the route. Keep this screen open while you walk; it works with no signal.',
    polygon: "Tap Start and walk the edge. The shape closes when you're back at the start. Keep this screen open while you walk; it works with no signal.",
  },
  corners: {
    line: 'At each turn, tap "Add this point" and hold still for a few seconds while the GPS settles.',
    polygon: 'At each corner, tap "Add this corner" and hold still for a few seconds while the GPS settles.',
  },
};

function stopRecording(): void {
  stopGps?.();
  stopGps = null;
  clearInterval(cornerTimer);
  cornerTimer = undefined;
}

function clearVertexMarkers(): void {
  vertexMarkers.forEach((m) => m.remove());
  vertexMarkers = [];
}

/** "6 points · 1 acre 10 guntas" or "5 points · 240 m". */
function shapeSummary(): string {
  const n = verts.length;
  const need = drawMode === 'line' ? 2 : 3;
  const size = drawMode === 'polygon' && n >= 3 ? formatArea(ringArea(verts)) : drawMode === 'line' && n >= 2 ? formatLength(lineLength(verts)) : '';
  const count = n < need ? `${plural(n, 'point')} · add ${need - n} more` : `${n} points`;
  const gps = drawHow !== 'map' && lastFix ? ` · GPS ±${Math.round(lastFix.accuracy)} m` : '';
  return [count, size].filter(Boolean).join(' · ') + gps;
}

// Capture is two steps so the MAP is the centre-piece while marking:
//   1. renderPlaceBar — a compact bar; position the crosshair and place the shape
//   2. detailsSheet   — the form slides up only once a shape is placed
// A "just photos" map has one step: each photo is a point (renderPhotoBar).
export function captureSheet(): void {
  const modes = orderedModes(S.meta.schema.geometry);
  drawMode = modes[0];
  verts = [];
  stopRecording();
  trace = null;
  if (modeOf(S.meta.schema) === 'photos_ai') { redrawDraw(); return renderPhotoBar(); }
  // A walk the phone cut short (the tab was killed in the background) comes back.
  const kept = loadWalk(sessionStorage, S.ctx.id);
  if (kept && modes.includes(kept.mode)) {
    drawMode = kept.mode;
    drawHow = kept.how;
    verts = kept.verts;
    if (kept.walking) trace = createTrace(kept.verts); // paused: Resume picks it up
  }
  redrawDraw();
  renderPlaceBar(modes);
}

/** Keeps a shape being marked with the GPS for this map (see walk-store.ts). */
function keepWalk(): void {
  if (drawMode === 'point' || drawHow === 'map') clearWalk(sessionStorage, S.ctx.id);
  else saveWalk(sessionStorage, S.ctx.id, { mode: drawMode, how: drawHow, verts, walking: !!trace });
}

function renderPlaceBar(modes: GeomMode[], focus?: string): void {
  const panel = document.getElementById('panel')!;
  const seg = modes.length > 1
    ? `<div class="seg" id="modesw" role="group" aria-label="What to add">${modes.map((m) => `<button type="button" data-m="${m}" aria-pressed="${m === drawMode}"${m === drawMode ? ' class="on"' : ''}>${cap(NOUN[m])}</button>`).join('')}</div>`
    : '';
  panel.innerHTML = `<div class="bar">
    ${seg}
    <div class="seg seg--how" id="howsw" role="group" aria-label="How to mark it">${(['map', 'walk', 'corners'] as DrawHow[]).map((h) => `<button type="button" data-h="${h}"></button>`).join('')}</div>
    <p class="hint" id="cap-help"></p>
    <div class="row" id="drawctl" style="display:none;align-items:center">
      <button type="button" id="vadd" class="accent"></button>
      <button type="button" id="vundo">Undo</button>
      <span class="hint" id="vcount" aria-live="polite"></span>
    </div>
    <button class="primary" id="place">Add ${NOUN[drawMode]}</button>
    <div id="lastadded" class="hint">${lastAdded}</div>
    <div id="outbox"></div>
  </div>`;
  void renderOutbox();

  const vadd = document.getElementById('vadd') as HTMLButtonElement;
  const syncDrawUI = (): void => {
    const shape = drawMode !== 'point';
    const how = shape ? drawHow : 'map';
    document.getElementById('cap-help')!.textContent = how === 'map' ? CAP_HELP[drawMode] : HOW_HELP[how][drawMode as 'line' | 'polygon'];
    const howsw = document.getElementById('howsw')!;
    howsw.hidden = !shape;
    if (shape) howsw.querySelectorAll<HTMLButtonElement>('button').forEach((b) => {
      b.textContent = HOW_LABEL[drawMode as 'line' | 'polygon'][b.dataset.h as DrawHow];
      setPressed(b, b.dataset.h === drawHow);
    });
    (document.getElementById('place') as HTMLButtonElement).textContent = trace ? `Finish, add ${NOUN[drawMode]} details` : `Add ${NOUN[drawMode]}`;
    document.getElementById('drawctl')!.style.display = shape ? 'flex' : 'none';
    vadd.disabled = !!cornerTimer;
    vadd.textContent = how === 'map' ? '+ Add point here'
      : how === 'walk' ? (trace ? (trace.paused() ? 'Resume' : 'Pause') : verts.length ? 'Walk it again' : 'Start walking')
      : cornerTimer ? `Hold still… ${cornerLeft}` : drawMode === 'polygon' ? '+ Add this corner' : '+ Add this point';
    const vcount = document.getElementById('vcount')!;
    // Quiet while a walk records (it changes on every GPS reading); it speaks once paused or stopped.
    vcount.setAttribute('aria-live', trace && !trace.paused() ? 'off' : 'polite');
    vcount.textContent = shapeSummary();
    document.querySelectorAll('#modesw button').forEach((b) => setPressed(b, (b as HTMLElement).dataset.m === drawMode));
    const ch = document.querySelector('.crosshair');
    ch?.classList.toggle('crosshair--draw', shape);
    ch?.classList.toggle('crosshair--off', shape && how !== 'map');
    syncVertexMarkers();
    keepWalk(); // every change to the shape (each GPS reading too) is kept for a reload
  };

  // Corners as handles to drag (not while recording; a long walk is simplified first).
  function syncVertexMarkers(): void {
    clearVertexMarkers();
    if (drawMode === 'point' || stopGps || verts.length > 60) return;
    verts.forEach((v, i) => {
      const el = document.createElement('div');
      el.className = 'vertex-handle';
      const m = new maplibregl.Marker({ element: el, draggable: true }).setLngLat(v).addTo(S.map);
      m.on('drag', () => { const ll = m.getLngLat(); verts[i] = [ll.lng, ll.lat]; redrawDraw(); });
      m.on('dragend', syncDrawUI);
      vertexMarkers.push(m);
    });
  }

  const finishWalk = (): void => {
    stopRecording();
    if (!trace) return;
    const pts = simplify(trace.points(), 1.5);
    // Back at the start: the ring closes itself, so drop the near-duplicate last point.
    if (drawMode === 'polygon' && pts.length > 3 && metresBetween(pts[0], pts[pts.length - 1]) < 8) pts.pop();
    verts = pts;
    trace = null;
    redrawDraw();
    syncDrawUI();
  };

  const startWalk = (): void => {
    trace = createTrace();
    verts = [];
    lastFix = null;
    redrawDraw();
    watchWalk();
  };

  // The GPS feeding the walk (a new one, or one brought back after a reload).
  const watchWalk = (): void => {
    const sleep = keepScreenOn();
    const stopWatch = watchFixes((f) => {
      lastFix = f;
      if (!trace) return;
      if (trace.add(f) === 'added') {
        verts = trace.points();
        redrawDraw();
        S.map.easeTo({ center: [f.lng, f.lat], duration: 300 });
        if (drawMode === 'polygon' && trace.closed()) { finishWalk(); toast('Back at the start: the area is closed ✓'); return; }
      }
      syncDrawUI();
    }, (m) => toast(m, 'error'));
    stopGps = () => { stopWatch(); sleep(); };
  };

  const addCorner = (): void => {
    const fixes: Fix[] = [];
    const sleep = keepScreenOn();
    const stopWatch = watchFixes((f) => { fixes.push(f); lastFix = f; }, (m) => toast(m, 'error'));
    stopGps = () => { stopWatch(); sleep(); };
    cornerLeft = CORNER_SECONDS;
    cornerTimer = setInterval(() => {
      cornerLeft--;
      if (cornerLeft > 0) { syncDrawUI(); return; }
      stopRecording();
      const c = averageFix(fixes);
      if (!c) toast('No good GPS reading here. Step into the open and try again.', 'error');
      else {
        verts.push([c.lng, c.lat]);
        lastFix = c;
        redrawDraw();
        S.map.easeTo({ center: [c.lng, c.lat], duration: 300 });
      }
      syncDrawUI();
    }, 1000);
  };

  syncDrawUI();

  const reset = (): void => { stopRecording(); trace = null; verts = []; lastFix = null; redrawDraw(); syncDrawUI(); };
  document.querySelectorAll<HTMLButtonElement>('#modesw button').forEach((b) => {
    b.onclick = () => { drawMode = b.dataset.m as GeomMode; reset(); };
  });
  document.querySelectorAll<HTMLButtonElement>('#howsw button').forEach((b) => {
    b.onclick = () => { drawHow = b.dataset.h as DrawHow; reset(); };
  });
  // Location requests start inside these tap handlers (iPhone ignores them after an await).
  vadd.onclick = () => {
    if (drawHow === 'map' || drawMode === 'point') verts.push(crosshairLngLat());
    else if (drawHow === 'walk') {
      if (!trace) startWalk();
      else if (trace.paused()) { trace.resume(); if (!stopGps) watchWalk(); }
      else trace.pause();
    } else if (!cornerTimer) addCorner();
    redrawDraw();
    syncDrawUI();
  };
  (document.getElementById('vundo') as HTMLButtonElement).onclick = () => {
    if (trace) trace.undo();
    verts.pop();
    redrawDraw();
    syncDrawUI();
  };
  (document.getElementById('place') as HTMLButtonElement).onclick = () => {
    if (trace) finishWalk();
    const geometry = drawGeometry(drawMode, verts, crosshairLngLat());
    if (!geometry) { toast(`A ${NOUN[drawMode]} needs ${drawMode === 'line' ? '2' : '3'} points or more`, 'error'); return; }
    stopRecording();
    clearVertexMarkers();
    detailsSheet(geometry, modes);
  };
  if (focus) focusSheet(panel, focus);
}

// "Just photos": each photo becomes a point where it was taken (the photo's own
// location, else the phone's, else the crosshair), and a model fills the form
// for the owner to check. Nothing else to fill in, so nothing to slow anyone down.
function renderPhotoBar(): void {
  const field = photoFields(S.meta.schema.fields)[0];
  const panel = document.getElementById('panel')!;
  panel.innerHTML = `<div class="bar">
    <p class="hint">Take a photo of each one. It's added where it was taken, and the details are filled in from the photo, then checked. Keep faces and number plates out of the frame.</p>
    <label class="btn primary photo-snap">📷 Take a photo<input type="file" accept="image/*" capture="environment" data-src="camera" hidden></label>
    <div class="row">
      <label class="btn photo-add--quiet" style="flex:1">From gallery<input type="file" accept="image/*" data-src="gallery" hidden></label>
      <input id="contributor" autocomplete="name" maxlength="120" placeholder="Your name (optional)" aria-label="Your name (optional, published with the data)" style="flex:1" />
    </div>
    <div id="lastadded" class="hint" aria-live="polite">${lastAdded}</div>
    <div id="outbox"></div>
  </div>`;
  void renderOutbox();
  const who = document.getElementById('contributor') as HTMLInputElement;
  who.value = loadContributorName();
  let phone: { lng: number; lat: number; at: number } | null = null;
  panel.querySelectorAll<HTMLLabelElement>('.photo-snap, .photo-add--quiet').forEach((l) => {
    // Ask for the phone's location in the same tap that opens the camera.
    l.addEventListener('click', () => {
      navigator.geolocation?.getCurrentPosition(
        (p) => { phone = { lng: p.coords.longitude, lat: p.coords.latitude, at: Date.now() }; },
        () => {}, { enableHighAccuracy: true, timeout: 15_000, maximumAge: 60_000 },
      );
    });
  });
  panel.querySelectorAll<HTMLInputElement>('input[type=file]').forEach((input) => {
    input.onchange = async () => {
      const file = input.files?.[0];
      input.value = '';
      if (!file) return;
      const last = document.getElementById('lastadded')!;
      last.textContent = 'Getting the photo ready…';
      try {
        const { bytes, meta: pm } = await preparePhoto(file, { dataSaver: !!S.meta.schema.data_saver, source: input.dataset.src as 'camera' | 'gallery' });
        // The camera's place first; the phone's (if fresh) next; the crosshair last.
        const fromPhoto = pm.lat !== undefined && pm.lng !== undefined && isInIndia(pm.lng, pm.lat);
        const fromPhone = !fromPhoto && phone && Date.now() - phone.at < 120_000 && isInIndia(phone.lng, phone.lat);
        const where: Coord = fromPhoto ? [pm.lng!, pm.lat!] : fromPhone ? [phone!.lng, phone!.lat] : crosshairLngLat();
        const geometry: GeoJSON.Point = { type: 'Point', coordinates: where };
        const contributor = who.value.trim();
        saveContributorName(contributor);
        const placed = fromPhoto ? 'where the photo was taken' : fromPhone ? 'at your location' : 'at the crosshair (no location in the photo or from the phone)';
        // A refused save keeps the photo made ready here, with a way to try again.
        const attempt = async (): Promise<void> => {
          const saved = await savePoint({
            collection_id: S.ctx.id, map_name: S.meta.name, token: S.ctx.token, geometry, properties: {}, contributor,
            label: 'Photo', noun: 'point', captured_at: earlierThanNow(pm.taken_at),
            photos: [{ client_id: newClientId(), field: field.key, bytes, meta: fromPhoto ? { ...pm, placed: true } : pm }],
          }).catch((e: Error | null): Saved => ({ state: 'refused', error: e?.message || "couldn't keep it on this phone" }));
          if (saved.state === 'refused') {
            last.innerHTML = `<span class="warn">Couldn't save: ${escapeHtml(saved.error)}.</span> <button type="button" class="ghost" id="photo-retry">Try again</button>`;
            const retry = last.querySelector<HTMLButtonElement>('#photo-retry')!;
            retry.onclick = () => { retry.disabled = true; last.textContent = 'Trying again…'; void attempt(); };
            return;
          }
          kept(geometry, saved.client_id, 'Photo added ✓');
          lastAdded = `✓ Saved on this phone ${placed}, sending…`;
          last.innerHTML = lastAdded;
        };
        await attempt();
      } catch (e) {
        last.textContent = (e as Error).message;
      }
    };
  });
}

/** A photo's time, kept as when the point was captured if it is in the past. */
function earlierThanNow(iso?: string): string | undefined {
  const t = iso ? Date.parse(iso) : NaN;
  return Number.isFinite(t) && t < Date.now() - 60_000 ? new Date(t).toISOString() : undefined;
}

function detailsSheet(geometry: GeoJSON.Geometry, modes: GeomMode[]): void {
  const fields = visibleFields(S.meta.schema.fields);
  const noun = NOUN[drawMode];
  const panel = document.getElementById('panel')!;
  const aiNote = modeOf(S.meta.schema) === 'form_ai' && fields.some((f) => f.type === 'photo')
    ? `<p class="hint">After it's sent, a model describes the photo and suggests answers for the map's owner to check. It won't change your answers.</p>` : '';
  panel.innerHTML = sheetHtml(`
      <strong ${SHEET_TITLE}>${cap(noun)} details</strong>
      <p class="hint">Placed on the map. Add the details, then save. Public places and assets only, not people.</p>
      ${fieldsHtml(fields)}
      <div id="photo-place" aria-live="polite"></div>
      ${aiNote}
      <label for="contributor">Your name <span class="hint">(optional, published with the data, remembered on this device)</span></label>
      <input id="contributor" autocomplete="name" maxlength="120" />`,
  { form: 'capform', back: 'cancel', primary: ['save', `Save ${noun}`] });
  (document.getElementById('contributor') as HTMLInputElement).value = loadContributorName();
  focusSheet(panel);
  wireChips(panel);

  // A point can move to where its photo was taken (and take the photo's time).
  let place = geometry;
  let capturedAt: string | undefined;
  let placedFrom: string | undefined; // the photo the point was moved to (its GPS may stay in the file)
  const placeBox = document.getElementById('photo-place')!;
  const offerPhotoPlace = (item: PhotoItem): void => {
    if (geometry.type !== 'Point' || item.meta.lat === undefined || item.meta.lng === undefined || !isInIndia(item.meta.lng, item.meta.lat)) return;
    const at: Coord = [item.meta.lng, item.meta.lat];
    const d = metresBetween(geometry.coordinates as Coord, at);
    if (d < 10) return;
    placeBox.innerHTML = `<div class="notice notice--inline"><div>This photo has a location, ${formatLength(d)} from the crosshair.</div><button type="button" id="use-photo-place">Use it for the point</button></div>`;
    document.getElementById('use-photo-place')!.onclick = () => {
      place = { type: 'Point', coordinates: at };
      capturedAt = earlierThanNow(item.meta.taken_at);
      placedFrom = item.client_id;
      placeBox.innerHTML = '<p class="ok">✓ The point is where the photo was taken.</p>';
      S.map.easeTo({ center: at, offset: crosshairScreenOffset(), duration: 300 });
    };
  };
  const photos = mountPhotoFields(panel, fields, !!S.meta.schema.data_saver, () => ({ onAdded: offerPhotoPlace }));

  // Back keeps a line/area's vertices so drawing work isn't lost.
  (document.getElementById('cancel') as HTMLButtonElement).onclick = () => { photos.forEach((p) => p.dispose()); renderPlaceBar(modes, '#place'); };

  (document.getElementById('save') as HTMLButtonElement).onclick = async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const form = document.getElementById('capform') as HTMLFormElement;
    if (!form.reportValidity()) return;
    if (photos.some((p) => p.busy())) { toast('One moment: a photo is still being made ready'); return; }
    const raw = readAnswers(panel, fields);
    const valid = validateRecordProperties(fields.filter((f) => f.type !== 'photo'), raw);
    if (!valid.ok) { toast(valid.error, 'error'); return; }
    const missing = photos.find((p) => p.field.required && !p.items().length);
    if (missing) { toast(`${missing.field.label}: add a photo`, 'error'); return; }
    btn.disabled = true;
    const contributor = (document.getElementById('contributor') as HTMLInputElement).value.trim();
    saveContributorName(contributor);
    // Kept on this phone first (photos too), then sent (straight away when there's
    // signal). A sent point's edit link joins "Your additions" (send-queue.ts): it's
    // the contributor's only way back to edit, delete or de-identify it (no accounts).
    const saved = await savePoint({
      collection_id: S.ctx.id, map_name: S.meta.name, token: S.ctx.token, geometry: place, properties: valid.properties,
      contributor, label: recordLabel(valid.properties, noun), noun, captured_at: capturedAt,
      photos: photos.flatMap((p) => p.items().map((it) => ({
        client_id: it.client_id, field: p.field.key, bytes: it.bytes!,
        meta: it.client_id === placedFrom ? { ...it.meta, placed: true } : it.meta,
      }))),
    }).catch((e: Error | null): Saved => ({ state: 'refused', error: e?.message || "couldn't keep it on this phone" }));
    if (saved.state === 'refused') {
      toast(`Couldn't save: ${saved.error}. Your details are kept, tap Save to retry.`, 'error');
      btn.disabled = false;
      return;
    }
    kept(place, saved.client_id, S.meta.moderation ? 'Added, pending review ✓' : 'Added ✓');
    lastAdded = `✓ Saved on this phone, sending…`;
    verts = []; redrawDraw();
    photos.forEach((p) => p.dispose()); // the bytes are kept with the point; the thumbnails go
    renderPlaceBar(modes); // back to the map, ready for the next one
  };
}
