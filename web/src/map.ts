// Lazy-loaded map renderer. Imports MapLibre + PMTiles only when the user clicks "view".
import maplibregl, { Map as MlMap } from 'maplibre-gl';
import { Protocol, PMTiles } from 'pmtiles';
import 'maplibre-gl/dist/maplibre-gl.css';
import { overlayLoader, VERBS_ENGINE, VERBS_MAP } from './loading';
import { catalogHolding, getCatalog, type Layer } from './catalog';
import { escapeHtml, triggerDownload } from './util';
import { popupValueHtml, popupEntries } from './popup-value';
import {
  BASEMAPS, baseStyle, basemapById, basemapInsertBefore, basemapLayers, getStoredBasemap, minimalPaint, setStoredBasemap,
  type BasemapId,
} from './basemaps';
import { onFirstRender, openGenerations, framesFromFile, showPopupAt } from './map-startup';
import {
  DATA_FILL, DATA_FILL_OPACITY, DATA_LINE, DATA_POINT, DATA_SELECTED, DATA_BASE_FILTERS, POLYGON_GEOM_FILTER,
  fillOutlineColor,
} from './map-paint';
import { showLayerError } from './layer-errors';
import { embedIframeHtml } from './embed-snippet';
import { imageFilename, captureMapPng } from './image-export';
import { filterColumnsInTiles, filterSummary, matchCountText, type ActiveFilter, type MaplibreFilter } from './filter-where';
import { featureCollectionBounds, INDIA_BBOX, type FC } from './validate';
import { reduceOverlay, initialOverlayState, type OverlayState, type OverlayAction, type Surface } from './view-overlays';
import { layerHeading, type LayerHeading } from './layer-display';
import { basePadding, paddingForPanelRect, sheetCameraPadding, type Padding } from './map-padding';
import { arrivalZoom, resolveLocateConfig } from './locate-config';
// Static (not dynamic) import: geolocation must be requested synchronously
// inside the tap handler. A dynamic import() pushes getCurrentPosition past the
// user-gesture window, which mobile Chrome silently drops (no prompt, no sheet).
// locate is tiny and folds into this already-lazy map chunk.
import { openLocate, closeLocate } from './locate';
import { wireKmlCheck } from './kml-check';
import { aboutLayerHtml, downloadListHtml, wardTableHtml, type AboutMeta } from './about-layer';
import { askAfterDownload, closeReportForm, onPin, onReportOpen, wireFeedback, type FeedbackLayer } from './layer-feedback';
import { usageLine, type Usage } from '../functions/lib/usage';
import { confirmLargeLoad, clearLargeLoad } from './large-load';
import { dlProxyUrl } from '../../shared/downloads.mjs';
import { breadcrumbsHtml, layerTrail } from '../../shared/breadcrumbs.mjs';
import { usesServerFilter } from '../../shared/large-load.mjs';
import { fetchWardIndex, type WardIndexFile } from './ward-index';
import { wireWardList } from './ward-list';
import { wardRowFor } from './locate-format';
import { buildFeatureFilter, parseAtParam } from './locate-actions';
import {
  fillColorExpr, noDataFilter, hatchPixels, legendHtml, combineFilters, type ChoroplethSpec,
} from '../../shared/choropleth.mjs';

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const MAX_POPUP_PROPS = 10;
const DATA_LAYERS = ['fill', 'fill-nodata', 'line-hit', 'line-halo', 'line', 'point'] as const;
const INTERACTIVE_LAYERS = ['fill', 'line-hit', 'point'] as const;
const POINT_GEOM_FILTER: maplibregl.FilterSpecification = DATA_BASE_FILTERS.point;
// The width of a line feature's invisible click and hover target, in px.
const LINE_HIT_WIDTH = 12;

// ---------------------------------------------------------------------------
// Module state
// ---------------------------------------------------------------------------

let map: MlMap | null = null;
// A data layer's own filter, kept under any user filter (each layer's geometry
// type, overview pieces, the no-data hatch of a value layer).
let baseFilters: Partial<Record<(typeof DATA_LAYERS)[number], maplibregl.FilterSpecification>> = {};
let filterAbort: AbortController | null = null;
let activeBasemap: BasemapId = 'minimal';
let layerBounds: [number, number, number, number] = INDIA_BBOX;
// Source-layer + level of the open layer, used by the locate "Zoom to it"
// highlight (filter the same source; pick a sensible arrival zoom by level).
let currentSourceLayer: string | undefined;
let currentLayerLevel: string | null = null;
// Coords from a shared ?at=lat,lng link, consumed by the next locate show()
// so the deep-link reproduces the result without the visitor's own GPS.
let pendingLocateCoords: { lat: number; lng: number } | null = null;
// Every open and close starts a new generation: an older open that resumes after
// an await (catalog, style, tile header, the large-load card) stops there.
const opens = openGenerations();
// Resolves at the map's `load`: the style is in and the data source can be added.
const styleLoaded = new WeakMap<MlMap, Promise<void>>();

// ---------------------------------------------------------------------------
// Single-open overlay controller
// ---------------------------------------------------------------------------
//
// The map chrome has three secondary surfaces — basemap picker, download menu,
// filter/export — that used to toggle independently, so on mobile (where each
// is a bottom sheet) opening one left the others stacked behind it. The pure
// reducer in view-overlays.ts is the single source of truth for which surface
// is open; this DOM layer applies that state. See spec-view-mobile-controls.md.

type SurfaceHandle = { btn: HTMLElement | null; show: () => void; hide: () => void };
const surfaceHandles: Partial<Record<Surface, SurfaceHandle>> = {};
let overlayState: OverlayState = initialOverlayState;

const isMobileViewport = (): boolean =>
  typeof window !== 'undefined' && window.matchMedia('(max-width: 640px)').matches;
const fitPadding = (): Padding => basePadding(isMobileViewport());

function applyOverlay(prevActive: Surface | null): void {
  const active = overlayState.active;
  if (prevActive && prevActive !== active) surfaceHandles[prevActive]?.hide();
  if (active) surfaceHandles[active]?.show();
  document.getElementById('map-scrim')?.classList.toggle('open', active !== null);
  // `sheet-open` hides MapLibre's control layer on mobile so the attribution +
  // zoom controls don't paint over the open sheet (their stacking context
  // fights the fixed sheet). See the max-width:640px block in the template.
  document.getElementById('map-overlay')?.classList.toggle('sheet-open', active !== null);
  for (const name of Object.keys(surfaceHandles) as Surface[]) {
    surfaceHandles[name]?.btn?.setAttribute('aria-expanded', String(name === active));
  }
  map?.resize();
  syncSheetPadding();
}

// Phone sheets (About, Download, Base map, Filter) cover the lower half of the
// map. While one is open the map's camera padding reserves that strip, so the
// layer is framed above the sheet; closing gives the map back (audit P6). The
// locate sheet is left out: it opens with a fly of its own to the found ward.
const PHONE_SHEETS = '.about-panel:not([hidden]), .filter-panel:not([hidden]), .map-popover.open';

function syncSheetPadding(): void {
  if (!map) return;
  const m = map;
  const sheet = isMobileViewport() ? document.querySelector<HTMLElement>(PHONE_SHEETS) : null;
  const next = sheetCameraPadding(m.getContainer().getBoundingClientRect(), sheet?.getBoundingClientRect() ?? null);
  if (m.getPadding().bottom === next.bottom) return;
  // The whole layer in view stays whole (above the sheet, or back on the full
  // map); a reader's own spot stays centred in the part of the map left clear.
  const v = m.getBounds();
  const whole = v.getWest() <= layerBounds[0] && v.getSouth() <= layerBounds[1] && v.getEast() >= layerBounds[2] && v.getNorth() >= layerBounds[3];
  if (whole) {
    m.setPadding(next);
    flyTo(layerBounds, { duration: 300 });
  } else {
    m.easeTo({ padding: next, duration: 300 });
  }
}

function dispatchOverlay(action: OverlayAction): void {
  const next = reduceOverlay(overlayState, action);
  if (next === overlayState) return;
  const prev = overlayState.active;
  overlayState = next;
  applyOverlay(prev);
}

function resetOverlays(): void {
  const prev = overlayState.active;
  overlayState = initialOverlayState;
  if (prev) surfaceHandles[prev]?.hide();
  document.getElementById('map-scrim')?.classList.remove('open');
  document.getElementById('map-overlay')?.classList.remove('sheet-open');
}

// A surface that dismisses itself (e.g. the filter panel's own close button)
// tells the controller so without re-triggering its hide(): the DOM is already
// gone, we just clear the state + chrome.
function notifyOverlayClosed(name: Surface): void {
  if (overlayState.active !== name) return;
  overlayState = initialOverlayState;
  document.getElementById('map-scrim')?.classList.remove('open');
  document.getElementById('map-overlay')?.classList.remove('sheet-open');
  surfaceHandles[name]?.btn?.setAttribute('aria-expanded', 'false');
  syncSheetPadding();
}

// A KML too big for Google My Maps asks before it downloads (Download menu, About panel, kml-check.ts).
wireKmlCheck();

// Outside-click dismisses the transient menus (basemap / download). Buttons and
// popovers stopPropagation, so this only fires on a true outside click. The
// filter panel and the scrim manage their own dismissal.
document.addEventListener(
  'click',
  () => {
    if (overlayState.active === 'basemap' || overlayState.active === 'download') {
      dispatchOverlay({ type: 'close' });
    }
  },
  { passive: true },
);
// Tapping the scrim (mobile) closes whatever sheet is open.
document.getElementById('map-scrim')?.addEventListener('click', () =>
  dispatchOverlay({ type: 'close' }),
);

// Register a popover-style surface (basemap, download). The button toggles it;
// returns a close fn for callers that complete an action and want to dismiss.
function registerPopover(name: Surface, btn: HTMLButtonElement, popover: HTMLElement): () => void {
  surfaceHandles[name] = {
    btn,
    show: () => popover.classList.add('open'),
    hide: () => popover.classList.remove('open'),
  };
  btn.onclick = (e) => {
    e.stopPropagation();
    dispatchOverlay({ type: 'toggle', surface: name });
  };
  popover.onclick = (e) => e.stopPropagation();
  return () => dispatchOverlay({ type: 'close' });
}

// Toolbar buttons hold an icon + a .tb-label span; set the text on the span so
// the icon survives (plain textContent would wipe it).
function setToolLabel(btn: HTMLElement, text: string): void {
  const label = btn.querySelector('.tb-label');
  if (label) label.textContent = text;
  else btn.textContent = text;
}

// ---------------------------------------------------------------------------
// PMTiles protocol + archive cache
// ---------------------------------------------------------------------------

const protocol = new Protocol();
maplibregl.addProtocol('pmtiles', protocol.tile);

const archives = new Map<string, PMTiles>();
function getArchive(url: string): PMTiles {
  let a = archives.get(url);
  if (!a) {
    a = new PMTiles(url);
    protocol.add(a);
    archives.set(url, a);
  }
  return a;
}

type PmtilesInfo = { header: Awaited<ReturnType<PMTiles['getHeader']>>; sourceLayer: string };

/** The archive's header and first vector layer: read as soon as the layer is known,
 *  alongside the style load, and awaited when the data is attached. */
async function readPmtiles(url: string): Promise<PmtilesInfo> {
  const archive = getArchive(url);
  const [header, metadata] = await Promise.all([archive.getHeader(), archive.getMetadata()]);
  const vlayers = (metadata as { vector_layers?: Array<{ id: string }> }).vector_layers || [];
  if (!vlayers.length) throw new Error('pmtiles has no vector_layers');
  return { header, sourceLayer: vlayers[0].id };
}

// Work that can wait for a quiet moment (prefetching a chunk the reader may want).
const whenIdle = (cb: () => void): void => {
  if ('requestIdleCallback' in window) window.requestIdleCallback(cb, { timeout: 4000 });
  else setTimeout(cb, 1500);
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function asBounds(b: [number, number, number, number]): [[number, number], [number, number]] {
  return [[b[0], b[1]], [b[2], b[3]]];
}

function flyTo(
  bounds: [number, number, number, number],
  opts?: { padding?: Padding; duration?: number },
): void {
  if (!map) return;
  map.fitBounds(asBounds(bounds), {
    padding: opts?.padding ?? fitPadding(),
    duration: opts?.duration ?? 600,
  });
}

function snapToIndiaIfLarge(bounds: [number, number, number, number]): [number, number, number, number] {
  const indiaArea = (INDIA_BBOX[2] - INDIA_BBOX[0]) * (INDIA_BBOX[3] - INDIA_BBOX[1]);
  const layerArea = (bounds[2] - bounds[0]) * (bounds[3] - bounds[1]);
  return layerArea / indiaArea > 0.5 ? INDIA_BBOX : bounds;
}


// Arrival framing: the base padding (clears the top controls), widened on the
// side an open panel covers.
function arrivalPadding(): Padding {
  const p = panelAwarePadding();
  const b = fitPadding();
  return {
    top: Math.max(b.top, p.top), bottom: Math.max(b.bottom, p.bottom),
    left: Math.max(b.left, p.left), right: Math.max(b.right, p.right),
  };
}

function panelAwarePadding(): Padding {
  const base = 20;
  // A phone's sheet is already reserved by the map's camera padding (syncSheetPadding).
  if (isMobileViewport()) return { top: base, bottom: base, left: base, right: base };
  const filter = document.querySelector<HTMLElement>('.filter-panel:not([hidden])');
  const about = document.querySelector<HTMLElement>('.about-panel:not([hidden])');
  const panel = filter ?? about;
  if (!panel) return { top: base, bottom: base, left: base, right: base };
  return paddingForPanelRect(panel.getBoundingClientRect(), window.innerWidth, base, filter ? 'right' : 'left');
}

// ---------------------------------------------------------------------------
// Basemap
// ---------------------------------------------------------------------------

// The minimal basemap follows the page's colour scheme (dark paint in dark
// mode), at start and when the scheme changes while the map is open.
const darkScheme = typeof matchMedia === 'function' ? matchMedia('(prefers-color-scheme: dark)') : null;
const mapScheme = (): 'light' | 'dark' => (darkScheme?.matches ? 'dark' : 'light');
darkScheme?.addEventListener('change', () => {
  const m = map;
  if (!m) return;
  for (const [id, prop, value] of minimalPaint(mapScheme())) if (m.getLayer(id)) m.setPaintProperty(id, prop, value);
});

// The map starts with the active basemap only (baseStyle); another is added the
// first time the reader picks it, under the data, then shown or hidden after that.
function addBasemap(m: MlMap, id: BasemapId): void {
  const b = basemapById(id);
  if (!b || m.getLayer(b.layers[0].id)) return;
  const style = m.getStyle();
  if (b.sprite && !style.sprite) m.setSprite(b.sprite);
  if (b.glyphs && !style.glyphs) m.setGlyphs(b.glyphs);
  for (const [sid, spec] of Object.entries(b.sources)) if (!m.getSource(sid)) m.addSource(sid, spec);
  const before = basemapInsertBefore(style.layers.map((l) => l.id));
  for (const lyr of basemapLayers(b, mapScheme())) m.addLayer(lyr, before);
  raiseIndiaOutline(m);
}

function showBasemap(m: MlMap, id: BasemapId): void {
  addBasemap(m, id);
  for (const b of BASEMAPS) {
    for (const lyr of b.layers) {
      if (m.getLayer(lyr.id)) m.setLayoutProperty(lyr.id, 'visibility', b.id === id ? 'visible' : 'none');
    }
  }
}

function setBasemap(id: BasemapId): void {
  activeBasemap = id;
  setStoredBasemap(id);
  const m = map;
  // Sources can't be added before the style has loaded: a pick made that early applies on load.
  if (m) void styleLoaded.get(m)?.then(() => { if (map === m && activeBasemap === id) showBasemap(m, id); });
}

// The minimal basemap's India outline draws over the data's fill, under its edges.
function raiseIndiaOutline(m: MlMap): void {
  if (m.getLayer('minimal-india-outline') && m.getLayer('line-halo')) m.moveLayer('minimal-india-outline', 'line-halo');
}

// ---------------------------------------------------------------------------
// Data layer rendering
// ---------------------------------------------------------------------------

const fadeInByZoom = (low: number, high: number): maplibregl.ExpressionSpecification =>
  ['interpolate', ['linear'], ['zoom'], 5, low, 9, high];

function addDataLayers(sourceId: string, sourceLayer?: string, choropleth?: ChoroplethSpec) {
  if (!map) return;
  const common = sourceLayer ? { 'source-layer': sourceLayer } : {};
  baseFilters = { ...DATA_BASE_FILTERS };
  map.addLayer({
    id: 'fill', type: 'fill', source: sourceId, ...common,
    filter: baseFilters.fill,
    // A value layer is graded by its column, opaque so the shades read true.
    paint: choropleth
      ? { 'fill-color': fillColorExpr(choropleth) as maplibregl.ExpressionSpecification, 'fill-opacity': 1,
          'fill-outline-color': fillOutlineColor(fillColorExpr(choropleth) as maplibregl.ExpressionSpecification) }
      : { 'fill-color': DATA_FILL, 'fill-opacity': DATA_FILL_OPACITY, 'fill-outline-color': fillOutlineColor(DATA_FILL) },
  });
  if (choropleth) {
    baseFilters['fill-nodata'] = combineFilters(
      POLYGON_GEOM_FILTER, noDataFilter(choropleth) as maplibregl.FilterSpecification,
    ) as maplibregl.FilterSpecification;
    if (!map.hasImage('nodata-hatch')) map.addImage('nodata-hatch', hatchPixels());
    map.addLayer({
      id: 'fill-nodata', type: 'fill', source: sourceId, ...common,
      filter: baseFilters['fill-nodata'],
      paint: { 'fill-pattern': 'nodata-hatch' },
    });
  }
  map.addLayer({
    id: 'line-hit', type: 'line', source: sourceId, ...common,
    filter: baseFilters['line-hit'],
    paint: { 'line-color': DATA_LINE, 'line-opacity': 0, 'line-width': LINE_HIT_WIDTH },
  });
  map.addLayer({
    id: 'line-halo', type: 'line', source: sourceId, ...common,
    filter: baseFilters['line-halo'],
    paint: {
      'line-color': '#ffffff',
      'line-width': ['interpolate', ['linear'], ['zoom'], 4, 1.5, 10, 3.5],
      // On a value layer the shades carry the map; edges fade in as you zoom.
      'line-opacity': choropleth ? fadeInByZoom(0.1, 0.75) : 0.75,
    },
  });
  map.addLayer({
    id: 'line', type: 'line', source: sourceId, ...common,
    filter: baseFilters.line,
    paint: {
      'line-color': DATA_LINE,
      'line-width': ['interpolate', ['linear'], ['zoom'], 4, 0.4, 10, 1.2],
      'line-opacity': choropleth ? fadeInByZoom(0.3, 0.85) : 0.85,
    },
  });
  map.addLayer({
    id: 'point', type: 'circle', source: sourceId, ...common,
    filter: POINT_GEOM_FILTER,
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 4, 3, 10, 5, 14, 7],
      'circle-color': DATA_POINT,
      'circle-opacity': 0.75,
      'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 4, 0.5, 10, 1],
      'circle-stroke-color': '#fff',
    },
  });

  raiseIndiaOutline(map);
}

// ---------------------------------------------------------------------------
// Locate "Zoom to it" — highlight the located feature + frame it
// ---------------------------------------------------------------------------

const HL_LAYERS = ['locate-hl-fill', 'locate-hl-line', 'locate-hl-circle'];
const HL_ACCENT = DATA_SELECTED;
/** The pending "frame the feature once tiles settle" handler, if any. */
let zoomFitOnIdle: (() => void) | null = null;

function clearLocateHighlight(): void {
  if (!map) return;
  for (const id of HL_LAYERS) if (map.getLayer(id)) map.removeLayer(id);
}

// Highlight the located feature in accent so it reads as "this one" among its
// neighbours (which stay rendered normally), then fly to it. Polygon → fill +
// line; point → circle (whichever the geometry matches paints; the others are
// no-ops). Called from the result sheet's "Zoom to it" with the user's point
// (contains) or the feature's point (nearest).
function highlightAndZoom(props: Record<string, unknown>, lng: number, lat: number): void {
  if (!map) return;
  clearLocateHighlight();
  const filter = buildFeatureFilter(props, tilePropertyKeys());
  const common = currentSourceLayer ? { 'source-layer': currentSourceLayer } : {};
  if (filter) {
    map.addLayer({ id: 'locate-hl-fill', type: 'fill', source: 'layer', ...common,
      filter: combineFilters(POLYGON_GEOM_FILTER, filter) as maplibregl.FilterSpecification,
      paint: { 'fill-color': HL_ACCENT, 'fill-opacity': 0.3 } });
    map.addLayer({ id: 'locate-hl-line', type: 'line', source: 'layer', ...common, filter,
      paint: { 'line-color': HL_ACCENT, 'line-opacity': 1,
        'line-width': ['interpolate', ['linear'], ['zoom'], 6, 2, 12, 3.5] } });
    // Circle only for point geometries — otherwise it beads every polygon vertex.
    map.addLayer({ id: 'locate-hl-circle', type: 'circle', source: 'layer', ...common,
      filter: combineFilters(POINT_GEOM_FILTER, filter) as maplibregl.FilterSpecification,
      paint: { 'circle-color': HL_ACCENT, 'circle-stroke-width': 2, 'circle-stroke-color': '#fff',
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 6, 14, 11] } });
  }

  const targetZoom = Math.max(map.getZoom(), arrivalZoom(currentLayerLevel));
  map.flyTo({ center: [lng, lat], zoom: targetZoom, duration: 700 });

  // Best-effort tighten to the feature's real bounds once tiles settle.
  // querySourceFeatures returns tile-clipped geometry, but the union bbox frames
  // the feature well when its tiles are loaded (they are, after the flyTo). A
  // point's bbox is ~zero-area, so we leave the flyTo zoom in that case.
  // One pending fit: a second "Zoom to it" replaces the first's, not stacks on it.
  if (zoomFitOnIdle) map.off('idle', zoomFitOnIdle);
  zoomFitOnIdle = null;
  if (!filter) return;
  const fit = () => {
    zoomFitOnIdle = null;
    if (!map) return;
    try {
      const feats = map.querySourceFeatures('layer', {
        ...(currentSourceLayer ? { sourceLayer: currentSourceLayer } : {}),
        filter,
      });
      if (!feats.length) return;
      const b = featureCollectionBounds({ type: 'FeatureCollection', features: feats } as unknown as FC);
      if (!b) return;
      if (b[2] - b[0] < 1e-4 && b[3] - b[1] < 1e-4) return; // a point — already framed
      map.fitBounds(asBounds(b), { padding: panelAwarePadding(), maxZoom: 15, duration: 500 });
    } catch { /* query/fit is best-effort */ }
  };
  zoomFitOnIdle = fit;
  map.once('idle', fit); // off() removes a once() listener too (MapLibre Evented)
}

// The ward list's "fly to this ward": the ward's features on the map (matched
// to its sidecar row the way locate reads them), highlighted and framed. Tiles
// hold only what is near the view, so when none is loaded the map first shows
// the whole layer and looks again. False when the ward isn't on the map.
async function flyToWard(idx: WardIndexFile, row: number): Promise<boolean> {
  const find = (m: MlMap) => m.querySourceFeatures('layer', currentSourceLayer ? { sourceLayer: currentSourceLayer } : {})
    .filter((f) => wardRowFor(f.properties, idx) === row);
  const m = map;
  if (!m) return false;
  let feats = find(m);
  if (!feats.length) {
    flyTo(layerBounds, { duration: 0 });
    await new Promise<void>((r) => m.once('idle', () => r()));
    if (map !== m) return false;
    feats = find(m);
  }
  const b = feats.length ? featureCollectionBounds({ type: 'FeatureCollection', features: feats } as unknown as FC) : null;
  if (!b) return false;
  highlightAndZoom(feats[0].properties, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2);
  return true;
}

// ---------------------------------------------------------------------------
// Popup
// ---------------------------------------------------------------------------

function bindPopupToLayers() {
  if (!map) return;
  const popup = new maplibregl.Popup({
    closeButton: false,
    closeOnClick: false,
    maxWidth: '320px',
    className: 'geo-popup',
  });

  function buildRows(props: Record<string, unknown> | null | undefined): string {
    return popupEntries(props, MAX_POPUP_PROPS)
      .map(
        ([k, v]) =>
          `<div class="geo-popup__row"><span class="geo-popup__k">${escapeHtml(k)}</span><span class="geo-popup__v">${popupValueHtml(v)}</span></div>`,
      )
      .join('');
  }

  let popupId: string | number | undefined;
  const showPopup = (e: maplibregl.MapMouseEvent & { features?: maplibregl.MapGeoJSONFeature[] }) => {
    const f = e.features?.[0];
    if (!f) return;
    const fid = (f.id as string | number | undefined)
      ?? f.properties?.OBJECTID
      ?? f.properties?.objectid
      ?? f.properties?.vil_lgd
      ?? f.properties?.soi_code
      // Stable per feature (never the cursor position, which changed on every
      // pixel and rebuilt the popup HTML on each mousemove).
      ?? JSON.stringify(f.properties ?? {});
    if (fid !== popupId) {
      popup.setHTML(buildRows(f.properties));
      popupId = fid;
    }
    showPopupAt(popup, e.lngLat, map!);
  };

  for (const id of INTERACTIVE_LAYERS) {
    map.on('mousemove', id, (e) => {
      map!.getCanvas().style.cursor = 'pointer';
      showPopup(e);
    });
    map.on('mouseleave', id, () => {
      map!.getCanvas().style.cursor = '';
      popup.remove();
      popupId = undefined;
    });
    map.on('click', id, showPopup);
  }
  map.on('click', (e) => {
    const hit = map!.queryRenderedFeatures(e.point, { layers: [...INTERACTIVE_LAYERS] });
    if (!hit.length) {
      popup.remove();
      popupId = undefined;
    }
  });
}

// ---------------------------------------------------------------------------
// Data source attachment
// ---------------------------------------------------------------------------

// `tiles` is the header read openLayer started (PMTiles layers); `live` says
// whether this open is still the current one after each wait.
async function attachData(m: MlMap, layer: Layer, tiles: Promise<PmtilesInfo> | null, live: () => boolean) {
  if (tiles && layer.pmtiles?.url) {
    const { header, sourceLayer } = await tiles;
    if (!live()) return;
    currentSourceLayer = sourceLayer;
    m.addSource('layer', {
      type: 'vector',
      url: `pmtiles://${layer.pmtiles.url}`,
      attribution: layer.source,
      minzoom: header.minZoom,
      maxzoom: header.maxZoom,
    });
    layerBounds = snapToIndiaIfLarge([header.minLon, header.minLat, header.maxLon, header.maxLat]);
    flyTo(layerBounds, { padding: arrivalPadding(), duration: 0 });
    addDataLayers('layer', sourceLayer, layer.choropleth);
  } else if (layer.geojson?.url) {
    // A whole-file load: if it is large or slow on this connection, the reader chooses first.
    await confirmLargeLoad(m.getContainer(), layer.geojson.bytes, dlProxyUrl(layer.geojson.url, 'geojson'));
    if (!live()) return;
    // No tile header to read bounds from. A small file (one city's community
    // layer) is fetched and read here for its extent, then handed over parsed (one
    // download). A large one goes to MapLibre by URL, parsed in its worker, not on
    // the page; those are national, so the view stays on India.
    let data: unknown = layer.geojson.url;
    if (framesFromFile(layer.geojson.bytes)) {
      try {
        const resp = await fetch(layer.geojson.url);
        if (resp.ok) {
          const fc = (await resp.json()) as FC;
          data = fc;
          const b = featureCollectionBounds(fc);
          if (b) layerBounds = snapToIndiaIfLarge(b);
        }
      } catch {
        // network/parse failure → fall back to the URL load + India bounds
      }
      if (!live()) return;
    }
    flyTo(layerBounds, { padding: arrivalPadding(), duration: 0 });
    currentSourceLayer = undefined;
    m.addSource('layer', { type: 'geojson', data: data as maplibregl.GeoJSONSourceSpecification['data'], attribution: layer.source });
    addDataLayers('layer', undefined, layer.choropleth);
  } else {
    throw new Error('no renderable source for ' + layer.id);
  }

  // A newly loaded tile may carry property names the sample has not seen.
  m.on('sourcedata', (e) => { if (e.sourceId === 'layer' && e.tile) tileKeys = null; });
  bindPopupToLayers();
}

// LGD state boundaries layered on top of any non-LGD layer for cross-source
// comparison and to show India-correct state boundaries over any basemap.
// Added after the data layer's first render, so its tiles don't compete with the data's.
async function addLgdOverlay(m: MlMap, catalogLayers: Layer[], activeLayerId: string, live: () => boolean): Promise<void> {
  if (activeLayerId === 'lgd_states') return;
  const lgd = catalogLayers.find((l) => l.id === 'lgd_states');
  if (!lgd?.pmtiles?.url) return;

  const { sourceLayer } = await readPmtiles(lgd.pmtiles.url);
  if (!live() || m.getSource('lgd-overlay')) return;
  m.addSource('lgd-overlay', {
    type: 'vector',
    url: `pmtiles://${lgd.pmtiles.url}`,
    attribution: 'India boundaries · LGD',
  });
  m.addLayer({
    id: 'lgd-overlay-line',
    type: 'line',
    source: 'lgd-overlay',
    'source-layer': sourceLayer,
    paint: {
      'line-color': '#8b7e6f',
      'line-width': ['interpolate', ['linear'], ['zoom'], 4, 0.3, 10, 0.7],
      'line-opacity': 0.3,
    },
  });
}

// ---------------------------------------------------------------------------
// Filter column loading
// ---------------------------------------------------------------------------

async function loadFilterColumns(
  layer: Layer,
  signal: AbortSignal,
): Promise<{ columns: import('./filter-schema').ColumnStats[]; rowCount: number } | null> {
  if (!layer.parquet?.url) return null;

  const { rankColumns, columnStatsSource } = await import('./filter-schema');
  const { loadBakedStats } = await import('./filter-stats');
  const large = usesServerFilter(layer);
  const baked = await loadBakedStats(layer.id, await getCatalog(), large);
  const source = columnStatsSource(!!baked, large);
  if (source === 'none') {
    console.warn('no filter stats file for large layer', layer.id); // scripts/bake_filter_stats.py
    return null;
  }

  let columns: import('./filter-schema').ColumnStats[];
  let rowCount: number;
  if (baked) { // source === 'baked'
    rowCount = baked.row_count;
    columns = baked.columns.map((c) => ({
      name: c.name,
      type: c.type,
      distinct: c.distinct,
      nullFrac: c.null_frac,
      min: c.min,
      max: c.max,
      topValues: c.top_values,
    }));
  } else {
    try {
      const { describeParquet } = await import('./filter-probe');
      if (signal.aborted) return null;
      const probe = await describeParquet(layer.parquet!.url);
      rowCount = probe.rowCount;
      columns = probe.columns;
    } catch (e) {
      console.warn('filter-probe failed for', layer.id, e);
      return null;
    }
  }
  if (signal.aborted) return null;

  if (baked?.column_groups?.length) {
    const drop = new Set<string>();
    for (const g of baked.column_groups) {
      for (const m of g.members) if (m !== g.canonical) drop.add(m);
    }
    columns = columns.filter((c) => !drop.has(c.name));
  }

  const ranked = rankColumns(columns, rowCount);
  if (!ranked.length) return null;
  return { columns: ranked, rowCount };
}

// ---------------------------------------------------------------------------
// Filter application
// ---------------------------------------------------------------------------

// The user's filter on every data layer, on top of each layer's own filter.
function setDataFilters(user: maplibregl.FilterSpecification | null): void {
  if (!map) return;
  for (const id of DATA_LAYERS) {
    if (map.getLayer(id)) map.setFilter(id, combineFilters(baseFilters[id], user) as maplibregl.FilterSpecification | null);
  }
}

// Value layers get a legend (column, unit, class ranges, no data) on the map.
function addLegend(container: HTMLElement, spec: ChoroplethSpec | undefined, unitNoun?: string): void {
  if (!spec) return;
  container.insertAdjacentHTML('beforeend', legendHtml(spec, unitNoun));
}

// The property names the layer's tiles carry, from a sample of the loaded
// features (a feature can omit a null property, so the sample is unioned).
// Null until a tile has loaded. Read once per set of loaded tiles: a filter
// change (each keystroke in a search box) reuses it until another tile loads.
let tileKeys: Set<string> | null = null;

function tilePropertyKeys(): Set<string> | null {
  if (tileKeys) return tileKeys;
  if (!map?.getSource('layer')) return null;
  const feats = map.querySourceFeatures('layer', currentSourceLayer ? { sourceLayer: currentSourceLayer } : {});
  if (!feats.length) return null;
  const keys = new Set<string>();
  for (const f of feats.slice(0, 200)) for (const k of Object.keys(f.properties ?? {})) keys.add(k);
  tileKeys = keys;
  return keys;
}

// The fit waiting for the map to settle after the latest filter change: one at a
// time, so typing doesn't stack a fit per keystroke.
let pendingFit: (() => void) | null = null;

function applyActiveFilters(
  filters: ActiveFilter[],
  mapFilter: MaplibreFilter,
): void {
  if (!map) return;
  const m = map;
  if (pendingFit) m.off('idle', pendingFit);
  pendingFit = null;
  const padding = panelAwarePadding();
  // No filter, or a column the tiles don't carry (it can't be drawn): show the
  // whole layer rather than a blank map (the DuckDB count and export still
  // apply the filter).
  if (!filters.length || !filterColumnsInTiles(filters, tilePropertyKeys())) {
    setDataFilters(null);
    flyTo(layerBounds, { padding, duration: 600 });
    return;
  }
  setDataFilters(mapFilter);

  // Frame the matches once the map settles. None in view means they may be off
  // screen: zoom out to the whole layer once and look again.
  let widened = false;
  const fit = () => {
    const features = m.queryRenderedFeatures(undefined, {
      layers: INTERACTIVE_LAYERS.filter((id) => m.getLayer(id)),
    });
    if (!features.length && !widened) {
      widened = true;
      m.once('idle', fit);
      flyTo(layerBounds, { padding, duration: 600 });
      return;
    }
    pendingFit = null;
    // Every geometry type: a line layer's matches (rivers, rail lines) frame too.
    const bounds = featureCollectionBounds({ type: 'FeatureCollection', features } as unknown as FC);
    if (bounds) m.fitBounds(asBounds(bounds), { padding, duration: 600 });
  };
  pendingFit = fit;
  m.once('idle', fit);
}

// ---------------------------------------------------------------------------
// Header button wiring
// ---------------------------------------------------------------------------

function wireDownloadButton(layer: Layer, heading: LayerHeading): void {
  const btn = document.getElementById('map-download') as HTMLButtonElement | null;
  const popover = document.getElementById('map-download-popover');
  if (!btn || !popover) return;
  const downloads = downloadListHtml(layer);
  btn.classList.add('shown');
  popover.innerHTML =
    (downloads
      ? `<div class="map-popover__title">Download whole layer</div>${downloads}` +
        // Filter exists only for a layer with a parquet file (wireFilterButton).
        (layer.parquet?.url ? `<div class="map-popover__foot">Need a slice? Use <strong>Filter</strong> to download only the features you pick.</div>` : '')
      : '') +
    `<div class="map-popover__title">Share this view</div>` +
    `<button class="map-popover__item map-popover__item--btn" data-action="copy-embed">
      <span class="map-popover__fmt">Copy embed code</span>
      <span class="map-popover__hint">paste into a blog post or report</span>
    </button>` +
    `<button class="map-popover__item map-popover__item--btn" data-action="export-png">
      <span class="map-popover__fmt">Export image (PNG)</span>
      <span class="map-popover__hint">current viewport, your active base map</span>
    </button>`;
  askOnDownload(popover, { id: layer.id, title: heading.title });
  const copyBtn = popover.querySelector<HTMLButtonElement>('[data-action="copy-embed"]');
  const exportBtn = popover.querySelector<HTMLButtonElement>('[data-action="export-png"]');
  copyBtn?.addEventListener('click', async (e) => {
    e.stopPropagation();
    const snippet = embedIframeHtml(layer.id, location.origin);
    try {
      await navigator.clipboard.writeText(snippet);
      const fmt = copyBtn.querySelector<HTMLElement>('.map-popover__fmt');
      if (fmt) {
        const original = fmt.textContent;
        fmt.textContent = '✓ Copied';
        setTimeout(() => { if (original) fmt.textContent = original; }, 1400);
      }
    } catch {
      prompt('Copy this iframe snippet:', snippet);
    }
  });
  exportBtn?.addEventListener('click', async (e) => {
    e.stopPropagation();
    if (!map) return;
    const fmt = exportBtn.querySelector<HTMLElement>('.map-popover__fmt');
    const original = fmt?.textContent ?? '';
    if (fmt) fmt.textContent = 'Rendering…';
    try {
      triggerDownload(await captureMapPng(map), imageFilename(layer.id));
      if (fmt) {
        fmt.textContent = '✓ Saved';
        setTimeout(() => { if (original) fmt.textContent = original; }, 1400);
      }
    } catch (err) {
      console.error('PNG export failed', err);
      if (fmt) {
        fmt.textContent = 'Export failed';
        setTimeout(() => { if (original) fmt.textContent = original; }, 1800);
      }
    }
  });
  registerPopover('download', btn, popover);
}

function wireBasemapButton(): void {
  const btn = document.getElementById('map-basemap') as HTMLButtonElement | null;
  const popover = document.getElementById('map-basemap-popover');
  if (!btn || !popover) return;
  btn.classList.add('shown');
  const closePopover = registerPopover('basemap', btn, popover);
  const render = () => {
    popover.innerHTML =
      `<div class="map-popover__title">Base map</div>` +
      BASEMAPS.map(
        (b) =>
          `<button class="map-popover__item map-popover__item--btn${
            b.id === activeBasemap ? ' is-active' : ''
          }" data-basemap="${b.id}" aria-pressed="${b.id === activeBasemap}">
            <span class="map-popover__fmt">${escapeHtml(b.name)}</span>
            <span class="map-popover__hint">${escapeHtml(b.hint)}</span>
          </button>`,
      ).join('');
    for (const el of popover.querySelectorAll<HTMLButtonElement>('[data-basemap]')) {
      el.addEventListener('click', (e) => {
        e.stopPropagation();
        const id = el.dataset.basemap as BasemapId;
        setBasemap(id);
        render();
        closePopover();
      });
    }
  };
  render();
}

// The filter's panel, its "Filtered" pill and the badge on the Filter button,
// gone (a new layer, or the map closing).
function removeFilterUi(btn: HTMLElement | null): void {
  document.querySelector('.filter-panel')?.remove();
  document.querySelector('.filter-pill')?.remove();
  if (btn) delete btn.dataset.filterCount;
  btn?.removeAttribute('aria-label');
}

// The map bar: the layer's title, then its meta line (hidden on phones).
function setMapTitle(el: HTMLElement, heading: LayerHeading): void {
  const name = document.createElement('span');
  name.className = 'map-title__name';
  name.textContent = heading.title;
  const meta = document.createElement('span');
  meta.className = 'map-title__meta';
  meta.textContent = heading.meta;
  el.replaceChildren(name, ' ', meta);
}

async function wireFilterButton(layer: Layer) {
  const btn = document.getElementById('map-filter') as HTMLButtonElement | null;
  if (!btn) return;
  filterAbort?.abort();
  filterAbort = new AbortController();
  const signal = filterAbort.signal;

  delete surfaceHandles.filter;
  btn.classList.remove('shown');
  removeFilterUi(btn);
  if (!layer.parquet?.url) return;

  btn.classList.add('shown');
  setToolLabel(btn, 'Filter');
  btn.disabled = false;

  // What the map is filtered by. Closing the panel keeps the filter, so while it
  // is closed a count badge on the Filter button and a pill over the map say so;
  // the pill's × clears it.
  let active: ActiveFilter[] = [];
  let activeMapFilter: MaplibreFilter = null;
  let matched: number | null = null;
  let total = 0;
  const pill = document.createElement('div');
  pill.className = 'filter-pill';
  pill.hidden = true;
  pill.innerHTML = `<button type="button" class="filter-pill__open"></button>` +
    `<button type="button" class="filter-pill__clear" aria-label="Clear filter">×</button>`;
  document.getElementById('map')?.appendChild(pill);
  const pillText = pill.querySelector<HTMLButtonElement>('.filter-pill__open')!;
  const filterPanel = () => document.querySelector<HTMLElement>('.filter-panel');
  // Opening the panel takes focus into it (its heading), not left on the map.
  const focusFilterPanel = () => filterPanel()?.querySelector<HTMLElement>('.filter-panel__title')?.focus({ preventScroll: true });
  const showFilterState = () => {
    if (active.length) {
      btn.dataset.filterCount = String(active.length);
      btn.setAttribute('aria-label', `Filter, ${active.length} active`);
    } else {
      delete btn.dataset.filterCount;
      btn.removeAttribute('aria-label');
    }
    const panel = filterPanel();
    pill.hidden = !active.length || !!(panel && !panel.hidden);
    pillText.textContent = `Filtered: ${filterSummary(active)}` + (matched != null ? ` · ${matchCountText(matched, total)}` : '');
  };
  const hideFilterPanel = () => {
    const panel = filterPanel();
    if (!panel || panel.hidden) return;
    panel.hidden = true;
    showFilterState();
    // Re-frame the matches for the map without the panel beside or over it.
    if (active.length) applyActiveFilters(active, activeMapFilter);
  };
  pillText.addEventListener('click', (e) => {
    e.stopPropagation();
    dispatchOverlay({ type: 'open', surface: 'filter' });
  }, { signal });
  pill.querySelector('.filter-pill__clear')!.addEventListener('click', (e) => {
    e.stopPropagation();
    clearFilter();
  }, { signal });

  // The columns are read the first time the panel opens, not with the map: for a
  // layer without baked stats that means DuckDB-WASM and a scan of the parquet.
  let columnsPromise: ReturnType<typeof loadFilterColumns> | null = null;
  const filterColumns = () => (columnsPromise ??= loadFilterColumns(layer, signal).catch((e) => {
    console.warn('filter columns failed for', layer.id, e);
    return null;
  }));

  const resetFilterChrome = () => {
    btn.disabled = false;
    setToolLabel(btn, 'Filter');
    applyActiveFilters([], null);
    flyTo(layerBounds, { padding: fitPadding() });
  };

  // The pill's ×: drop the panel (and with it the picked values) and the filter.
  const clearFilter = () => {
    filterPanel()?.remove();
    active = [];
    activeMapFilter = null;
    matched = null;
    resetFilterChrome();
    showFilterState();
  };

  const openFilterPanel = async () => {
    const existing = filterPanel();
    if (existing) { // already built (open, or closed with its filter kept)
      existing.hidden = false;
      showFilterState();
      focusFilterPanel();
      return;
    }
    const container = document.getElementById('map')!;

    const panel = document.createElement('div');
    panel.className = 'filter-panel';
    panel.innerHTML = `<div style="padding:24px;color:var(--muted);font-size:var(--fs-base)"></div>`;
    container.appendChild(panel);
    const msg = panel.firstElementChild!;
    let vi = 0;
    msg.textContent = VERBS_ENGINE[0];
    const timer = setInterval(() => { msg.textContent = VERBS_ENGINE[++vi % VERBS_ENGINE.length]; }, 1800);

    const result = await filterColumns();
    clearInterval(timer);
    panel.remove();
    if (signal.aborted || !result) {
      notifyOverlayClosed('filter');
      return;
    }

    const { columns: ranked, rowCount } = result;
    btn.disabled = true;
    setToolLabel(btn, 'Loading…');
    try {
      const { mountFilterPanel } = await import('./filter');
      if (signal.aborted) {
        notifyOverlayClosed('filter');
        return;
      }
      total = rowCount;
      mountFilterPanel(layer, container, ranked, rowCount, {
        onClose: () => {
          hideFilterPanel();
          notifyOverlayClosed('filter');
        },
        onActiveFiltersChange: (filters, mapFilter) => {
          active = filters;
          activeMapFilter = mapFilter;
          applyActiveFilters(filters, mapFilter);
          showFilterState();
        },
        onCount: (n) => {
          matched = n;
          showFilterState();
        },
      });
      focusFilterPanel();
      if (map) {
        requestAnimationFrame(() => {
          if (isMobileViewport()) syncSheetPadding();
          else flyTo(layerBounds, { padding: panelAwarePadding(), duration: 300 });
        });
      }
    } catch (e) {
      console.error('filter panel failed to load', e);
    } finally {
      btn.disabled = false;
      setToolLabel(btn, 'Filter');
    }
  };

  // The filter panel is a persistent workspace, not a transient menu: on
  // desktop it stays beside the basemap/download dropdowns and closes only from
  // its own button or ×. On mobile every surface is a bottom sheet competing for
  // the same space, so switching away closes it. Closing keeps the filter.
  surfaceHandles.filter = {
    btn,
    show: () => { void openFilterPanel(); },
    hide: () => { if (isMobileViewport() || overlayState.active === null) hideFilterPanel(); },
  };

  btn.addEventListener(
    'click',
    () => dispatchOverlay({ type: 'toggle', surface: 'filter' }),
    { signal },
  );
}

// Find-my-location toolbar item. Shows only on locate-enabled layers (ward
// layers built-in for now; others opt in via level_meta.locate_label). Uses the
// reserved `findward` overlay surface; the flow + result sheet live in locate.ts.
function wireLocateButton(
  layer: Layer,
  levelMeta: { locate_label?: string; locate_mode?: string } | undefined,
): void {
  const btn = document.getElementById('map-locate') as HTMLButtonElement | null;
  const sheet = document.getElementById('locate-sheet');
  if (!btn || !sheet) return;

  delete surfaceHandles.findward;
  btn.classList.remove('shown', 'locating');

  const config = resolveLocateConfig(layer, levelMeta);
  if (!config) return; // layer not locate-enabled → no item in the bar

  setToolLabel(btn, config.label);
  btn.setAttribute('aria-label', config.label);
  btn.classList.add('shown');

  surfaceHandles.findward = {
    btn,
    show: () => {
      btn.classList.add('locating');
      // Synchronous: opens the sheet ("Locating you…") and fires
      // getCurrentPosition in the same tap, so the prompt actually appears.
      openLocate({
        layerId: layer.id, config, sheet, btn,
        onZoom: highlightAndZoom,
        coords: pendingLocateCoords ?? undefined,
        onClose: () => dispatchOverlay({ type: 'close' }),
      });
      pendingLocateCoords = null;
    },
    hide: () => {
      btn.classList.remove('locating');
      closeLocate(sheet);
    },
  };

  btn.onclick = (e) => {
    e.stopPropagation();
    dispatchOverlay({ type: 'toggle', surface: 'findward' });
  };
}

// The report form takes the bottom of a phone screen and a tap on the map places
// its pin: an open sheet (and the scrim over the map behind it) goes first, or
// the scrim takes the tap (audit P4).
onReportOpen(() => { if (isMobileViewport()) dispatchOverlay({ type: 'close' }); });

// The problem report's pin, while its form is open (layer-feedback.ts).
let pinMarker: maplibregl.Marker | null = null;
onPin((p) => {
  if (!p || !map) { pinMarker?.remove(); pinMarker = null; return; }
  (pinMarker ??= new maplibregl.Marker({ color: '#F28C28' })).setLngLat([p.lng, p.lat]).addTo(map);
});

/** After a download from `root` (the About panel or the Download menu), ask once whether the layer was useful.
 *  On the links themselves: the Download menu outlives a layer, its links do not. */
function askOnDownload(root: HTMLElement, layer: FeedbackLayer): void {
  for (const a of root.querySelectorAll('a[download]')) a.addEventListener('click', () => askAfterDownload(layer, () => map));
}

// "About this layer": the answer, licence, downloads and (ward maps) the ward
// list, in a left drawer on desktop and a bottom sheet on phones. Opens by
// default on wide screens so the page leads with the answer; the ward list is
// fetched the first time the panel shows.
const ABOUT_OPEN_BY_DEFAULT = '(min-width: 1100px)';

function wireAboutButton(layer: Layer, levelMeta: AboutMeta, heading: LayerHeading, container: HTMLElement): void {
  const btn = document.getElementById('map-about') as HTMLButtonElement | null;
  delete surfaceHandles.about;
  if (!btn) return;
  const panel = document.createElement('aside');
  panel.className = 'about-panel';
  panel.id = 'map-about-panel';
  panel.hidden = true;
  panel.setAttribute('aria-labelledby', 'about-title');
  panel.innerHTML = `<button type="button" class="about-panel__close" aria-label="Close">×</button>` +
    aboutLayerHtml({ layer, meta: levelMeta, heading });
  panel.querySelector('.about-panel__close')?.addEventListener('click', () => dispatchOverlay({ type: 'close' }));
  const fbLayer = { id: layer.id, title: heading.title };
  askOnDownload(panel, fbLayer);
  container.appendChild(panel);
  // The usage line and the ward list are fetched the first time the panel shows
  // (closed by default on phones and narrow screens, where many never open it).
  let asked = false;
  surfaceHandles.about = {
    btn,
    show: () => {
      panel.hidden = false;
      if (asked) return;
      asked = true;
      fetch(`/api/v1/usage?layer=${encodeURIComponent(layer.id)}`)
        .then((r) => (r.ok ? (r.json() as Promise<Usage>) : null))
        .then((u) => {
          // How much the layer is used (downloads, API and MCP queries).
          const el = panel.querySelector<HTMLElement>('[data-usage]');
          if (u && el) { el.textContent = usageLine(u); el.hidden = false; }
        })
        .catch(() => {});
      // Useful (its count and this person's vote), Report a problem, and how many problems are open.
      void wireFeedback(panel, fbLayer, () => map);
      // Fills only the ward slot: re-rendering the panel would drop the reader's focus.
      fetchWardIndex(layer.id).then((idx) => {
        const slot = panel.querySelector<HTMLElement>('[data-ward-slot]');
        if (!idx || !slot || !panel.isConnected) return;
        slot.innerHTML = wardTableHtml(idx);
        wireWardList(slot, idx.rows, (row) => {
          // On a phone the sheet goes, so the ward shows on the whole map; About reopens as it was.
          if (isMobileViewport()) dispatchOverlay({ type: 'close' });
          void flyToWard(idx, row).then((found) => {
            const say = slot.querySelector<HTMLElement>('[data-ward-count]');
            if (!found && say) say.textContent = `Ward ${idx.rows[row].no} is not on the map here.`;
          });
        });
      });
    },
    hide: () => { panel.hidden = true; },
  };
  btn.classList.add('shown');
  btn.onclick = (e) => {
    e.stopPropagation();
    dispatchOverlay({ type: 'toggle', surface: 'about' });
  };
  if (window.matchMedia(ABOUT_OPEN_BY_DEFAULT).matches && !new URLSearchParams(location.search).has('at')) {
    dispatchOverlay({ type: 'open', surface: 'about' });
  }
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

export async function openLayer(layerId: string, opts: { titleEl: HTMLElement }) {
  const gen = opens.next();
  resetOverlays();
  closeReportForm();
  const container = document.getElementById('map')!;
  container.innerHTML = '';
  if (map) {
    map.remove();
    map = null;
  }
  const loader = overlayLoader(container, VERBS_MAP);
  // The map and its basemap don't depend on the layer, so they start before the
  // catalog arrives; the data is attached once both are in.
  activeBasemap = getStoredBasemap();
  layerBounds = INDIA_BBOX;
  tileKeys = null;
  const m = new maplibregl.Map({
    container,
    style: baseStyle(activeBasemap, mapScheme()),
    bounds: INDIA_BBOX,
    fitBoundsOptions: { padding: fitPadding() },
    attributionControl: false,
  });
  map = m;
  const live = () => opens.isCurrent(gen) && map === m;
  const loaded = new Promise<void>((resolve) => m.once('load', () => resolve()));
  styleLoaded.set(m, loaded);
  m.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), 'top-right');
  // Attribution as a compact (i) docked top-left, off the bottom bar; it expands
  // on tap (satisfies the licence). Scale is desktop-only — on mobile it just
  // clutters the bottom edge where the toolbar now lives.
  m.addControl(new maplibregl.AttributionControl({ compact: true }), 'top-left');
  if (!isMobileViewport()) m.addControl(new maplibregl.ScaleControl({ unit: 'metric' }));
  // MapLibre opens the compact attribution on load (a full-width credit strip
  // over the map top). Collapse it to just the (i); it still expands on tap.
  m.once('load', () => {
    const a = container.querySelector('.maplibregl-ctrl-attrib.maplibregl-compact');
    a?.classList.remove('maplibregl-compact-show');
    a?.removeAttribute('open');
  });

  try {
    // A day-old cached catalog may predate this layer: catalogHolding asks once more before "unknown layer".
    const cat = await catalogHolding(layerId);
    if (!live()) return;
    const layer = cat.layers?.find((l) => l.id === layerId);
    const crumbs = document.getElementById('map-crumbs');
    if (!layer) {
      crumbs?.replaceChildren();
      opts.titleEl.textContent = `unknown layer: ${layerId}`;
      loader.dismiss();
      return;
    }
    // The tile header is read alongside the style load (awaited in attachData).
    const tiles = layer.pmtiles?.url ? readPmtiles(layer.pmtiles.url) : null;
    tiles?.catch(() => {}); // a failure surfaces where attachData awaits it
    // The bar shows the layer's /layers card title ("Districts (2024)") and a
    // short meta line ("785 districts · LGD"), never a raw id or a row count.
    const levelMeta = cat.level_meta?.[layerId];
    const heading = layerHeading(layer, cat.level_meta, cat.layers ?? []);
    setMapTitle(opts.titleEl, heading);
    // Home / All layers / <theme> above the title, the page's own trail (functions/view).
    if (crumbs) crumbs.innerHTML = breadcrumbsHtml(layerTrail(layer, heading.title, cat.categories), { className: 'crumbs map-crumbs' });

    wireFilterButton(layer).catch((e) => console.warn('wireFilterButton failed', e));
    wireDownloadButton(layer, heading);
    wireBasemapButton();
    currentLayerLevel = layer.level;
    wireLocateButton(layer, levelMeta);
    wireAboutButton(layer, levelMeta, heading, container);

    await loaded;
    if (!live()) return;
    await attachData(m, layer, tiles, live);
    if (!live()) return;
    addLegend(container, layer.choropleth, levelMeta?.unit);
    // Once the data is on screen: the loader goes, then the extras that would
    // otherwise compete with the data's own requests.
    onFirstRender(m, 'layer', () => {
      if (!live()) return;
      loader.dismiss();
      addLgdOverlay(m, cat.layers ?? [], layer.id, live).catch((e) => console.warn('LGD overlay failed', e));
      if (layer.parquet?.url) whenIdle(() => void import('./filter'));
    });
    m.once('idle', () => {
      if (!live()) return;
      // ?at=lat,lng deep-link (from Share): reproduce the located result and
      // zoom/highlight using the shared coords, not the visitor's own GPS.
      const at = parseAtParam(new URLSearchParams(location.search).get('at'));
      if (at && surfaceHandles.findward) {
        pendingLocateCoords = at;
        dispatchOverlay({ type: 'toggle', surface: 'findward' });
      }
    });
  } catch (e) {
    if (!live()) return;
    console.error('opening the layer failed', e);
    loader.dismiss();
    showLayerError(container, e);
  }
}

export function closeLayer() {
  clearLargeLoad(document);
  closeReportForm();
  opens.next(); // an open still in flight stops at its next step
  if (map) {
    map.remove();
    map = null;
  }
  pendingFit = null;
  tileKeys = null;
  filterAbort?.abort();
  filterAbort = null;
  resetOverlays();
  const btn = document.getElementById('map-filter') as HTMLButtonElement | null;
  btn?.classList.remove('shown');
  removeFilterUi(btn);
  const locateBtn = document.getElementById('map-locate');
  locateBtn?.classList.remove('shown', 'locating');
  const locateSheet = document.getElementById('locate-sheet');
  if (locateSheet) { locateSheet.classList.remove('open'); locateSheet.innerHTML = ''; }
  for (const p of document.querySelectorAll('.map-popover.open')) p.classList.remove('open');
}

/** Escape: close what is open on the map (a popover, sheet, the filter panel or the
 *  large-load card) and say so; false when nothing was, so the map itself closes. */
export function closeTopSurface(): boolean {
  // The problem report form sits over the map, outside the overlay states.
  if (closeReportForm()) return true;
  if (overlayState.active === 'filter') {
    // The panel's own close: hides it on desktop too, and keeps the filter.
    const close = document.querySelector<HTMLButtonElement>('.filter-panel__close');
    if (close) { close.click(); return true; }
  }
  if (overlayState.active) {
    dispatchOverlay({ type: 'close' });
    return true;
  }
  // The large-map card is not closed on its own: declining the load leaves an
  // empty map, so Escape there closes the map (closeLayer clears the card).
  return false;
}
