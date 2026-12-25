// Lazy-loaded map renderer. Imports MapLibre + PMTiles only when the user clicks "view".
// This module is the map's lifecycle (open, attach data, close) and its overlay
// controller; the toolbar is map-toolbar.ts and the Filter panel map-filter-ui.ts.
import maplibregl, { Map as MlMap } from 'maplibre-gl';
import { Protocol, PMTiles } from 'pmtiles';
import 'maplibre-gl/dist/maplibre-gl.css';
import { overlayLoader, VERBS_MAP } from './loading';
import { catalogHolding, type Layer } from './catalog';
import { escapeHtml } from './util';
import { popupValueHtml, popupEntries, popupFeatureId } from './popup-value';
import {
  BASEMAPS, baseStyle, basemapById, basemapInsertBefore, basemapLayers, getStoredBasemap, minimalPaint, setStoredBasemap,
  type BasemapId,
} from './basemaps';
import { onFirstRender, openGenerations, framesFromFile, showPopupAt } from './map-startup';
import {
  DATA_FILL, DATA_FILL_OPACITY, DATA_LINE, DATA_POINT, DATA_SELECTED, DATA_BASE_FILTERS, POLYGON_GEOM_FILTER,
  INTERACTIVE_LAYERS, fillOutlineColor,
} from './map-paint';
import { showLayerError } from './layer-errors';
import { featureCollectionBounds, INDIA_BBOX, type FC } from './validate';
import { reduceOverlay, initialOverlayState, type OverlayState, type OverlayAction, type Surface } from './view-overlays';
import { mapBar, mapTitleHtml } from './map-bar';
import { basePadding, maxPadding, searchPadding, paddingForPanelRect, sheetCameraPadding, type Padding } from './map-padding';
import { asBounds, containsBounds, isPointSized, snapToIndiaIfLarge, type Bounds } from './map-bounds';
import { arrivalZoom } from './locate-config';
import { wireKmlCheck } from './kml-check';
import { closeReportForm, onPin, onReportOpen } from './layer-feedback';
import { confirmLargeLoad, clearLargeLoad } from './large-load';
import { dlProxyUrl } from '../../shared/downloads.mjs';
import { fetchWardIndex, type WardIndexFile } from './ward-index';
import { wardPopupRows, wardRowFor } from './locate-format';
import { buildFeatureFilter, parseAtParam, parseBboxParam } from './locate-actions';
import {
  fillColorExpr, kindLineExpr, noDataFilter, NOT_KNOWN_HATCH, sortKeyExpr, hatchPixels, legendHtml, combineFilters, type ChoroplethSpec,
} from '../../shared/choropleth.mjs';
import {
  closeToolbar, wireAboutButton, wireBasemapButton, wireDownloadButton, wireLocateButton,
  type MapContext, type SurfaceHandle,
} from './map-toolbar';
import { closeFilterUi, wireFilterButton } from './map-filter-ui';
import { closeMapSearch, fetchNameIndex, mountMapSearch, unmountMapSearch, type MapSearchHooks } from './map-search';
import type { NameIndex, Place } from './name-index';
import { middle } from './place-search';
import { countAround } from './count-around';

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const MAX_POPUP_PROPS = 10;
const DATA_LAYERS = ['fill', 'fill-nodata', 'line-hit', 'line-halo', 'line', 'point'] as const;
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
let activeBasemap: BasemapId = 'minimal';
let layerBounds: Bounds = INDIA_BBOX;
// Source-layer + level of the open layer, used by the locate "Zoom to it"
// highlight (filter the same source; pick a sensible arrival zoom by level).
let currentSourceLayer: string | undefined;
let currentLayerLevel: string | null = null;
let currentLayerId = '';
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
  if (containsBounds([v.getWest(), v.getSouth(), v.getEast(), v.getNorth()], layerBounds)) {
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

function flyTo(
  bounds: Bounds,
  opts?: { padding?: Padding; duration?: number },
): void {
  if (!map) return;
  map.fitBounds(asBounds(bounds), {
    padding: opts?.padding ?? fitPadding(),
    duration: opts?.duration ?? 600,
  });
}

// Where a layer opens: the place its link frames (?bbox=, a town from the home
// search), else the whole layer.
function arrivalBounds(): Bounds {
  return parseBboxParam(new URLSearchParams(location.search).get('bbox')) ?? layerBounds;
}

// Arrival framing: the base padding (clears the top controls), widened on the
// side an open panel covers.
function arrivalPadding(): Padding {
  return maxPadding(fitPadding(), panelAwarePadding());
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
  const kinds = choropleth?.classes ? choropleth : null;
  const onTop = kinds && (sortKeyExpr(kinds) as maplibregl.ExpressionSpecification);
  baseFilters = { ...DATA_BASE_FILTERS };
  map.addLayer({
    id: 'fill', type: 'fill', source: sourceId, ...common,
    filter: baseFilters.fill,
    // A value layer is graded by its column, opaque so the shades read true; one coloured by kind lets the streets show.
    ...(onTop ? { layout: { 'fill-sort-key': onTop } } : {}),
    paint: choropleth
      ? { 'fill-color': fillColorExpr(choropleth) as maplibregl.ExpressionSpecification, 'fill-opacity': kinds ? 0.75 : 1,
          'fill-outline-color': fillOutlineColor(fillColorExpr(choropleth) as maplibregl.ExpressionSpecification) }
      : { 'fill-color': DATA_FILL, 'fill-opacity': DATA_FILL_OPACITY, 'fill-outline-color': fillOutlineColor(DATA_FILL) },
  });
  if (choropleth) {
    baseFilters['fill-nodata'] = combineFilters(
      POLYGON_GEOM_FILTER, noDataFilter(choropleth) as maplibregl.FilterSpecification,
    ) as maplibregl.FilterSpecification;
    const hatch = kinds ? 'not-known-hatch' : 'nodata-hatch';
    if (!map.hasImage(hatch)) map.addImage(hatch, kinds ? hatchPixels(8, NOT_KNOWN_HATCH) : hatchPixels());
    map.addLayer({
      id: 'fill-nodata', type: 'fill', source: sourceId, ...common,
      filter: baseFilters['fill-nodata'],
      paint: { 'fill-pattern': hatch },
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
      'line-opacity': kinds ? 0 : choropleth ? fadeInByZoom(0.1, 0.75) : 0.75,
    },
  });
  map.addLayer({
    id: 'line', type: 'line', source: sourceId, ...common,
    filter: baseFilters.line,
    ...(onTop ? { layout: { 'line-sort-key': onTop } } : {}),
    paint: {
      'line-color': kinds ? kindLineExpr(kinds, NOT_KNOWN_HATCH) as maplibregl.ExpressionSpecification : DATA_LINE,
      'line-width': ['interpolate', ['linear'], ['zoom'], 4, 0.4, 10, 1.2],
      'line-opacity': choropleth && !kinds ? fadeInByZoom(0.3, 0.85) : 0.85,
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

function cancelPendingFit(): void {
  if (zoomFitOnIdle) map?.off('idle', zoomFitOnIdle);
  zoomFitOnIdle = null;
}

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
  const filter = highlight(buildFeatureFilter(props, tilePropertyKeys()));

  const targetZoom = Math.max(map.getZoom(), arrivalZoom(currentLayerLevel));
  map.flyTo({ center: [lng, lat], zoom: targetZoom, duration: 700 });

  // Best-effort tighten to the feature's real bounds once tiles settle.
  // querySourceFeatures returns tile-clipped geometry, but the union bbox frames
  // the feature well when its tiles are loaded (they are, after the flyTo). A
  // point's bbox is ~zero-area, so we leave the flyTo zoom in that case.
  // One pending fit: a second "Zoom to it" replaces the first's, not stacks on it.
  cancelPendingFit();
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
      if (isPointSized(b)) return; // a point — already framed
      map.fitBounds(asBounds(b), { padding: panelAwarePadding(), maxZoom: 15, duration: 500 });
    } catch { /* query/fit is best-effort */ }
  };
  zoomFitOnIdle = fit;
  map.once('idle', fit); // off() removes a once() listener too (MapLibre Evented)
}

// The accent layers over the features a filter picks.
function highlight(filter: maplibregl.FilterSpecification | null): maplibregl.FilterSpecification | null {
  if (!map) return null;
  clearLocateHighlight();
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
  return filter;
}

// The search box's "take me there": frames the place, then finds the feature itself among the tiles that loaded
// (by the name the index carries, else what lies at the place's middle), highlights it and returns its properties.
let placeSeq = 0; // the latest pick, or the clearing of it: an older one still waiting for the map stops

// What an earlier step left behind must not hold the map or pull it back: "Zoom to it"'s waiting fit, its highlight,
// and the strip a closing phone sheet still reserves. Returns the padding that frames the place.
function readyForPlace(m: MlMap): Padding {
  cancelPendingFit();
  clearLocateHighlight();
  if (isMobileViewport()) {
    if (m.getPadding().bottom) m.setPadding({ top: 0, bottom: 0, left: 0, right: 0 });
    return searchPadding(m.getContainer().getBoundingClientRect(), true);
  }
  return maxPadding(panelAwarePadding(), searchPadding(m.getContainer().getBoundingClientRect(), false));
}

async function goToPlace(place: Place, index: NameIndex): Promise<Record<string, unknown> | null> {
  const m = map;
  if (!m) return null;
  const mine = ++placeSeq;
  const framing = readyForPlace(m);
  const [w, s, e, n] = place.bbox;
  if (isPointSized(place.bbox)) m.flyTo({ center: [(w + e) / 2, (s + n) / 2], zoom: Math.max(arrivalZoom(currentLayerLevel), 14), duration: 700 });
  else m.fitBounds(asBounds(place.bbox), { padding: framing, maxZoom: 15, duration: 700 });
  await new Promise<void>((r) => m.once('idle', () => r()));
  if (map !== m || mine !== placeSeq) return null;
  const layers = INTERACTIVE_LAYERS.filter((id) => m.getLayer(id));
  const names = [index.search.name].flat();
  const bare = (v: unknown): string => String(v ?? '').replace(/\s+/g, ' ').trim();
  const named = (f: maplibregl.MapGeoJSONFeature): string | undefined => names.find((c) => {
    const v = bare(f.properties[c]);
    return v !== '' && (place.name.startsWith(v) || place.name === `${index.search.label} ${v}`) && place.name.endsWith(v);
  });
  const a = m.project([w, n]);
  const b = m.project([e, s]);
  const inView = m.queryRenderedFeatures([[a.x - 6, a.y - 6], [b.x + 6, b.y + 6]], { layers });
  const hit = inView.find(named) ?? m.queryRenderedFeatures(m.project([(w + e) / 2, (s + n) / 2]), { layers })[0];
  if (!hit) return null;
  const col = named(hit);
  highlight(col ? (['==', ['get', col], hit.properties[col]] as maplibregl.FilterSpecification)
    : buildFeatureFilter(hit.properties, tilePropertyKeys()));
  return hit.properties;
}

// The search box's other kind of pick, a place this layer does not name: frames it, and says what the layer has
// there: the feature at its middle, else how many lie around it (the API counts them: tiles leave features out).
async function goToArea(place: Place): Promise<{ line: string; props: Record<string, unknown> | null } | null> {
  const m = map;
  const layerId = currentLayerId;
  if (!m) return null;
  const mine = ++placeSeq;
  const framing = readyForPlace(m);
  const [lng, lat] = middle(place.bbox);
  if (isPointSized(place.bbox)) m.flyTo({ center: [lng, lat], zoom: 13, duration: 700 });
  else m.fitBounds(asBounds(place.bbox), { padding: framing, maxZoom: 14, duration: 700 });
  await new Promise<void>((r) => m.once('idle', () => r()));
  const current = () => map === m && mine === placeSeq;
  if (!current()) return null;
  const hit = m.queryRenderedFeatures(m.project([lng, lat]), { layers: INTERACTIVE_LAYERS.filter((id) => m.getLayer(id)) })[0];
  if (hit) {
    highlight(buildFeatureFilter(hit.properties, tilePropertyKeys()));
    return { line: isPointSized(place.bbox) ? 'On this map, here:' : `On this map, at the middle of ${place.name}:`, props: hit.properties };
  }
  const line = await countAround(layerId, place).catch(() => null);
  return current() ? { line: line ?? `The map shows what lies in ${place.name}.`, props: null } : null;
}

const searchHooks: MapSearchHooks = {
  goTo: goToPlace,
  goToArea,
  clear: () => { placeSeq++; cancelPendingFit(); clearLocateHighlight(); flyTo(layerBounds, { padding: panelAwarePadding() }); },
  rowsHtml: popupRowsHtml,
  makeRoom: () => { if (isMobileViewport() || overlayState.active === 'about' || overlayState.active === 'findward') dispatchOverlay({ type: 'close' }); },
};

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

// The open ward map's sidecar, for the official ward name its pop-up adds (null until it loads, or none).
let popupWards: WardIndexFile | null = null;

function popupRowsHtml(props: Record<string, unknown> | null | undefined): string {
  const rows = popupEntries(props, MAX_POPUP_PROPS);
  return [...wardPopupRows(props, popupWards, rows), ...rows]
    .map(([k, v]) => `<div class="geo-popup__row"><span class="geo-popup__k">${escapeHtml(k)}</span><span class="geo-popup__v">${popupValueHtml(v)}</span></div>`)
    .join('');
}

function bindPopupToLayers() {
  if (!map) return;
  const popup = new maplibregl.Popup({
    closeButton: false,
    closeOnClick: false,
    maxWidth: '320px',
    className: 'geo-popup',
  });

  let popupId: string | number | undefined;
  let builtWith: WardIndexFile | null = null;
  const showPopup = (e: maplibregl.MapMouseEvent & { features?: maplibregl.MapGeoJSONFeature[] }) => {
    const f = e.features?.[0];
    if (!f) return;
    const fid = popupFeatureId(f);
    // rebuilt when the sidecar arrives too, so an open pop-up gains the name
    if (fid !== popupId || builtWith !== popupWards) {
      popup.setHTML(popupRowsHtml(f.properties));
      popupId = fid;
      builtWith = popupWards;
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
    flyTo(arrivalBounds(), { padding: arrivalPadding(), duration: 0 });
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
    flyTo(arrivalBounds(), { padding: arrivalPadding(), duration: 0 });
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

// ---------------------------------------------------------------------------
// Report form
// ---------------------------------------------------------------------------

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

// What the toolbar and the filter panel reach of the open map (map-toolbar.ts).
const ctx: MapContext = {
  map: () => map,
  layerBounds: () => layerBounds,
  surfaces: surfaceHandles,
  activeSurface: () => overlayState.active,
  dispatchOverlay,
  notifyOverlayClosed,
  isMobileViewport,
  fitPadding,
  panelAwarePadding,
  syncSheetPadding,
  flyTo,
  tilePropertyKeys,
  setDataFilters,
  activeBasemap: () => activeBasemap,
  setBasemap,
  highlightAndZoom,
  flyToWard,
  takeLocateCoords: () => {
    const at = pendingLocateCoords;
    pendingLocateCoords = null;
    return at;
  },
};

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

export async function openLayer(layerId: string, opts: { titleEl: HTMLElement }) {
  const gen = opens.next();
  resetOverlays();
  closeReportForm();
  unmountMapSearch();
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
  popupWards = null;
  // cached and shared with the ward list and locate; resolves null at once for a layer that is not a ward map
  void fetchWardIndex(layerId).then((idx) => { if (live()) popupWards = idx; });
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
    const names = fetchNameIndex(layerId);
    // The tile header is read alongside the style load (awaited in attachData).
    const tiles = layer.pmtiles?.url ? readPmtiles(layer.pmtiles.url) : null;
    tiles?.catch(() => {}); // a failure surfaces where attachData awaits it
    // The bar shows the layer's /layers card title ("Districts (2024)") and a
    // short meta line ("785 districts · LGD"), never a raw id or a row count.
    const levelMeta = cat.level_meta?.[layerId];
    // Home / All layers / <theme> above the title, the page's own trail (functions/view).
    // A /view/<id> page already carries the same bar from the edge (map-bar.ts).
    const { heading, crumbsHtml } = mapBar(layer, cat);
    opts.titleEl.innerHTML = mapTitleHtml(heading);
    if (crumbs) crumbs.innerHTML = crumbsHtml;

    wireFilterButton(ctx, layer).catch((e) => console.warn('wireFilterButton failed', e));
    wireDownloadButton(ctx, layer, heading);
    wireBasemapButton(ctx);
    currentLayerLevel = layer.level;
    currentLayerId = layer.id;
    wireLocateButton(ctx, layer, levelMeta);
    wireAboutButton(ctx, layer, levelMeta, heading, container);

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
    // A layer with no names of its own still has a box: it goes to places. Nothing waits for it.
    void names.then((index) => { if (live()) mountMapSearch(container, index, { layerId, extent: layerBounds }, searchHooks); });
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
  tileKeys = null;
  resetOverlays();
  closeFilterUi();
  closeToolbar();
  unmountMapSearch();
}

/** Escape: close what is open on the map (a popover, sheet, the filter panel or the
 *  large-load card) and say so; false when nothing was, so the map itself closes. */
export function closeTopSurface(): boolean {
  // The problem report form sits over the map, outside the overlay states.
  if (closeReportForm()) return true;
  if (closeMapSearch()) return true;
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
