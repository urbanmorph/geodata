// The MapLibre map of the /c/<id> app: mounting it, the crosshair, the base map
// switcher, the offline note, and the overlay of the map's records.
import maplibregl from 'maplibre-gl';
import { setBasemap, setStoredBasemap, BASEMAPS, type BasemapId } from './basemap';
import { jsonWithOfflineCopy } from './api';
import { basemapOfflineNote, isConnectionError } from './offline-notes';
import { geometryLngLats } from './geo/coords';
import { escapeHtml } from './util';
import { ACCENT, type Feature, S, allRecords } from './app-state';

/** A GeoJSON source's area fill (<id>-fill) and its line and area edges (<id>-line). */
export function addShapeLayers(id: string, fill: maplibregl.FillLayerSpecification['paint'], line: maplibregl.LineLayerSpecification['paint']): void {
  S.map.addLayer({ id: `${id}-fill`, type: 'fill', source: id, filter: ['==', '$type', 'Polygon'], paint: fill });
  S.map.addLayer({ id: `${id}-line`, type: 'line', source: id, filter: ['!=', '$type', 'Point'], paint: line });
}

export function marker(coords: number[], color = ACCENT): maplibregl.Marker | undefined {
  if (coords.length >= 2) return new maplibregl.Marker({ color }).setLngLat([coords[0], coords[1]]).addTo(S.map);
}

// The lng/lat under the crosshair. The crosshair rides above the sheet (not at
// the map's geometric centre), so read its real screen position and unproject:
// the placed point is exactly what the user sees targeted. Falls back to the map
// centre when there is no visible crosshair (missing, or display:none in view mode).
export function crosshairLngLat(): [number, number] {
  const ch = document.querySelector('.crosshair') as HTMLElement | null;
  const cr = S.map.getCanvas().getBoundingClientRect();
  if (ch) {
    const r = ch.getBoundingClientRect();
    if (r.width !== 0) {
      const ll = S.map.unproject([r.left + r.width / 2 - cr.left, r.top + r.height / 2 - cr.top]);
      return [ll.lng, ll.lat];
    }
  }
  const c = S.map.getCenter();
  return [c.lng, c.lat];
}

// The crosshair's offset from the map centre, in screen px. Pass as a flyTo/easeTo
// `offset` to bring a coordinate UNDER the crosshair (locate, or framing an edited
// point). [0,0] when there is no visible crosshair, so it is a safe no-op.
export function crosshairScreenOffset(): [number, number] {
  const ch = document.querySelector('.crosshair') as HTMLElement | null;
  if (!ch) return [0, 0];
  const r = ch.getBoundingClientRect();
  if (r.width === 0) return [0, 0];
  const cr = S.map.getCanvas().getBoundingClientRect();
  return [r.left + r.width / 2 - cr.left - cr.width / 2, r.top + r.height / 2 - cr.top - cr.height / 2];
}

// The on-map "Base map" switcher: a button + a small list of the four basemaps
// (plain buttons, the chosen one pressed; not an ARIA menu, which needs arrow keys).
// Switching flips layer visibility (setBasemap), so overlays + markers survive.
export function installBasemapSwitcher(initial: BasemapId): void {
  const btn = document.getElementById('basemapbtn');
  const menu = document.getElementById('basemapmenu');
  if (!btn || !menu) return;
  let active = initial;
  const close = (): void => { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); };
  const render = (): void => {
    menu.innerHTML = BASEMAPS.map((b) => `<button type="button" aria-pressed="${b.id === active}" class="basemap-opt${b.id === active ? ' on' : ''}" data-b="${b.id}"><strong>${escapeHtml(b.name)}</strong><span class="hint">${escapeHtml(b.hint)}</span></button>`).join('');
    menu.querySelectorAll<HTMLButtonElement>('.basemap-opt').forEach((o) => {
      o.onclick = () => { active = o.dataset.b as BasemapId; setBasemap(S.map, active); setStoredBasemap(active); render(); close(); };
    });
  };
  btn.onclick = (e) => {
    e.stopPropagation();
    if (menu.hidden) { render(); menu.hidden = false; btn.setAttribute('aria-expanded', 'true'); } else close();
  };
  document.addEventListener('click', (e) => { if (!menu.hidden && !menu.contains(e.target as Node) && e.target !== btn) close(); });
  render();
}

/** The map in #map: compact attribution bottom-left (so it never sits under the
 *  locate button, bottom-right), and the "Loading map…" note gone once it loads. */
export function mountMap(style: maplibregl.StyleSpecification, center: [number, number], zoom: number): maplibregl.Map {
  const m = new maplibregl.Map({ container: 'map', style, center, zoom, attributionControl: false });
  m.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-left');
  m.on('load', () => document.getElementById('maploading')?.remove());
  return m;
}

/** Brings a located position under the crosshair. */
export const easeToFix = (lngLat: [number, number]): void => { S.map.easeTo({ center: lngLat, zoom: 16, offset: crosshairScreenOffset() }); };

let recordShapes: GeoJSON.Feature[] = [];

// The records overlay: one accumulating source for existing + just-added
// points, lines and polygons. Points draw as a circle layer, not DOM markers:
// hundreds of markers are each moved on every frame of a pan (slow on phones).
// Only a queued point keeps a (grey) DOM marker until it's sent.
function syncRecordShapes(): void {
  if (!S.map.isStyleLoaded()) return;
  const data = { type: 'FeatureCollection', features: recordShapes } as GeoJSON.FeatureCollection;
  const src = S.map.getSource('records') as maplibregl.GeoJSONSource | undefined;
  if (src) { src.setData(data); return; }
  S.map.addSource('records', { type: 'geojson', data });
  addShapeLayers('records', { 'fill-color': ACCENT, 'fill-opacity': 0.1 }, { 'line-color': ACCENT, 'line-width': 2, 'line-opacity': 0.7 });
  S.map.addLayer({ id: 'records-point', type: 'circle', source: 'records', filter: ['==', '$type', 'Point'], paint: { 'circle-radius': 6, 'circle-color': ACCENT, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 } });
}

export function addRecordShape(geometry: GeoJSON.Geometry): void {
  recordShapes.push({ type: 'Feature', geometry, properties: {} });
  syncRecordShapes();
}

let didFit = false; // fit the camera to the data once, on first load (see fitToFeatures)

export async function loadRecords(): Promise<void> {
  try {
    // Published-only on the capture map (admin's un-moderated pins live in the queue).
    // Kept on the phone (up to ~500 KB) so a map opened offline still shows what others added.
    // Every published record, not just the server's first page.
    const { data: fc } = await jsonWithOfflineCopy<{ features: Feature[] }>(
      `collect:records:${S.ctx.id}`,
      async () => new Response(JSON.stringify({ features: await allRecords<Feature>('published', true) })),
      localStorage, 500_000);
    recordShapes = [];
    for (const f of fc.features || []) {
      if (f.geometry) recordShapes.push({ type: 'Feature', geometry: f.geometry as GeoJSON.Geometry, properties: {} });
    }
    if (recordShapes.length) syncRecordShapes();
    fitToFeatures(fc.features || []);
  } catch { /* map still usable */ }
}

// When the background tiles can't load for lack of a connection, say so over the
// map (naming the basemap), and that points still save; hide it once back online.
export function watchBasemapConnection(): void {
  const owner = new Map(BASEMAPS.flatMap((b) => Object.keys(b.sources).map((id) => [id, b] as const)));
  S.map.on('error', (e: { sourceId?: string; error?: unknown }) => {
    const basemap = e.sourceId ? owner.get(e.sourceId) : undefined;
    if (!basemap || !isConnectionError(e.error, navigator.onLine)) return;
    let note = document.getElementById('mapnote');
    if (!note) {
      note = Object.assign(document.createElement('div'), { id: 'mapnote', className: 'map-note' });
      note.setAttribute('role', 'status');
      document.getElementById('map')?.appendChild(note);
    }
    note.textContent = basemapOfflineNote(basemap);
  });
  window.addEventListener('online', () => document.getElementById('mapnote')?.remove());
}

// Zoom/pan so all the loaded features sit in the viewport (above the sheet). Runs
// once (a map full of points opening at India level looks empty); an empty first
// load doesn't burn the one-shot, so the fit still happens when data first arrives.
export function fitToFeatures(feats: Feature[]): void {
  if (didFit) return;
  const b = new maplibregl.LngLatBounds();
  for (const f of feats) {
    if (f.geometry && 'coordinates' in f.geometry) {
      for (const ll of geometryLngLats(f.geometry.coordinates)) b.extend(ll);
    }
  }
  if (b.isEmpty()) return;
  didFit = true;
  // --sheet-h may not be measured yet on the admin path; fall back to a generous
  // share of the viewport so points never fit UNDER where the sheet will be.
  const sheetH = parseFloat(getComputedStyle(document.getElementById('app')!).getPropertyValue('--sheet-h')) || Math.round(window.innerHeight * 0.45);
  S.map.fitBounds(b, { padding: { top: 64, bottom: Math.round(sheetH) + 48, left: 40, right: 40 }, maxZoom: 16, duration: 0 });
}
