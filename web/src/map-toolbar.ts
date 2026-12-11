// The layer map's toolbar: the title bar, About, Base map, Download and the
// locate item (the Filter button is map-filter-ui.ts). Each wirer registers its
// surface with map.ts's single-open overlay controller through a MapContext;
// map.ts keeps the map itself, its lifecycle and that controller.
import type { Map as MlMap, FilterSpecification } from 'maplibre-gl';
import type { Layer } from './catalog';
import { escapeHtml, flashLabel, triggerDownload } from './util';
import { BASEMAPS, type BasemapId } from './basemaps';
import { embedIframeHtml } from './embed-snippet';
import { imageFilename, captureMapPng } from './image-export';
import type { OverlayAction, Surface } from './view-overlays';
import type { LayerHeading } from './layer-display';
import type { Padding } from './map-padding';
import type { Bounds } from './map-bounds';
import { resolveLocateConfig } from './locate-config';
// Static (not dynamic) import: geolocation must be requested synchronously
// inside the tap handler. A dynamic import() pushes getCurrentPosition past the
// user-gesture window, which mobile Chrome silently drops (no prompt, no sheet).
// locate is tiny and folds into this already-lazy map chunk.
import { openLocate, closeLocate } from './locate';
import { aboutLayerHtml, downloadListHtml, wardTableHtml, type AboutMeta } from './about-layer';
import { askAfterDownload, wireFeedback, type FeedbackLayer } from './layer-feedback';
import { usageLine, type Usage } from '../functions/lib/usage';
import { fetchWardIndex, type WardIndexFile } from './ward-index';
import { wireWardList } from './ward-list';

export type SurfaceHandle = { btn: HTMLElement | null; show: () => void; hide: () => void };

/** What the toolbar and the filter panel need from the open map (map.ts makes one). */
export interface MapContext {
  map(): MlMap | null;
  /** The open layer's extent. */
  layerBounds(): Bounds;
  /** The overlay controller's surfaces: a wirer sets (or deletes) its own. */
  surfaces: Partial<Record<Surface, SurfaceHandle>>;
  activeSurface(): Surface | null;
  dispatchOverlay(action: OverlayAction): void;
  /** A surface that closed itself (the filter panel's ×) clears the state. */
  notifyOverlayClosed(name: Surface): void;
  isMobileViewport(): boolean;
  fitPadding(): Padding;
  panelAwarePadding(): Padding;
  syncSheetPadding(): void;
  flyTo(bounds: Bounds, opts?: { padding?: Padding; duration?: number }): void;
  /** The property names the layer's tiles carry (null until a tile loads). */
  tilePropertyKeys(): Set<string> | null;
  /** The user's filter on every data layer, on top of each layer's own. */
  setDataFilters(user: FilterSpecification | null): void;
  activeBasemap(): BasemapId;
  setBasemap(id: BasemapId): void;
  highlightAndZoom(props: Record<string, unknown>, lng: number, lat: number): void;
  flyToWard(idx: WardIndexFile, row: number): Promise<boolean>;
  /** Coords from a shared ?at= link, handed to the next locate once. */
  takeLocateCoords(): { lat: number; lng: number } | null;
}

// Toolbar buttons hold an icon + a .tb-label span; set the text on the span so
// the icon survives (plain textContent would wipe it).
export function setToolLabel(btn: HTMLElement, text: string): void {
  const label = btn.querySelector('.tb-label');
  if (label) label.textContent = text;
  else btn.textContent = text;
}

// The map bar: the layer's title, then its meta line (hidden on phones).
export function setMapTitle(el: HTMLElement, heading: LayerHeading): void {
  const name = document.createElement('span');
  name.className = 'map-title__name';
  name.textContent = heading.title;
  const meta = document.createElement('span');
  meta.className = 'map-title__meta';
  meta.textContent = heading.meta;
  el.replaceChildren(name, ' ', meta);
}

// Register a popover-style surface (basemap, download). The button toggles it;
// returns a close fn for callers that complete an action and want to dismiss.
function registerPopover(ctx: MapContext, name: Surface, btn: HTMLButtonElement, popover: HTMLElement): () => void {
  ctx.surfaces[name] = {
    btn,
    show: () => popover.classList.add('open'),
    hide: () => popover.classList.remove('open'),
  };
  btn.onclick = (e) => {
    e.stopPropagation();
    ctx.dispatchOverlay({ type: 'toggle', surface: name });
  };
  popover.onclick = (e) => e.stopPropagation();
  return () => ctx.dispatchOverlay({ type: 'close' });
}

/** After a download from `root` (the About panel or the Download menu), ask once whether the layer was useful.
 *  On the links themselves: the Download menu outlives a layer, its links do not. */
function askOnDownload(ctx: MapContext, root: HTMLElement, layer: FeedbackLayer): void {
  for (const a of root.querySelectorAll('a[download]')) a.addEventListener('click', () => askAfterDownload(layer, ctx.map));
}

export function wireDownloadButton(ctx: MapContext, layer: Layer, heading: LayerHeading): void {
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
  askOnDownload(ctx, popover, { id: layer.id, title: heading.title });
  const copyBtn = popover.querySelector<HTMLButtonElement>('[data-action="copy-embed"]');
  const exportBtn = popover.querySelector<HTMLButtonElement>('[data-action="export-png"]');
  copyBtn?.addEventListener('click', async (e) => {
    e.stopPropagation();
    const snippet = embedIframeHtml(layer.id, location.origin);
    try {
      await navigator.clipboard.writeText(snippet);
      const fmt = copyBtn.querySelector<HTMLElement>('.map-popover__fmt');
      if (fmt) flashLabel(fmt, '✓ Copied', 1400);
    } catch {
      prompt('Copy this iframe snippet:', snippet);
    }
  });
  exportBtn?.addEventListener('click', async (e) => {
    e.stopPropagation();
    const m = ctx.map();
    if (!m) return;
    const fmt = exportBtn.querySelector<HTMLElement>('.map-popover__fmt');
    const original = fmt?.textContent ?? '';
    if (fmt) fmt.textContent = 'Rendering…';
    try {
      triggerDownload(await captureMapPng(m), imageFilename(layer.id));
      if (fmt) flashLabel(fmt, '✓ Saved', 1400, original);
    } catch (err) {
      console.error('PNG export failed', err);
      if (fmt) flashLabel(fmt, 'Export failed', 1800, original);
    }
  });
  registerPopover(ctx, 'download', btn, popover);
}

export function wireBasemapButton(ctx: MapContext): void {
  const btn = document.getElementById('map-basemap') as HTMLButtonElement | null;
  const popover = document.getElementById('map-basemap-popover');
  if (!btn || !popover) return;
  btn.classList.add('shown');
  const closePopover = registerPopover(ctx, 'basemap', btn, popover);
  const render = () => {
    const activeBasemap = ctx.activeBasemap();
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
        ctx.setBasemap(id);
        render();
        closePopover();
      });
    }
  };
  render();
}

// Find-my-location toolbar item. Shows only on locate-enabled layers (ward
// layers built-in for now; others opt in via level_meta.locate_label). Uses the
// reserved `findward` overlay surface; the flow + result sheet live in locate.ts.
export function wireLocateButton(
  ctx: MapContext,
  layer: Layer,
  levelMeta: { locate_label?: string; locate_mode?: string } | undefined,
): void {
  const btn = document.getElementById('map-locate') as HTMLButtonElement | null;
  const sheet = document.getElementById('locate-sheet');
  if (!btn || !sheet) return;

  delete ctx.surfaces.findward;
  btn.classList.remove('shown', 'locating');

  const config = resolveLocateConfig(layer, levelMeta);
  if (!config) return; // layer not locate-enabled → no item in the bar

  setToolLabel(btn, config.label);
  btn.setAttribute('aria-label', config.label);
  btn.classList.add('shown');

  ctx.surfaces.findward = {
    btn,
    show: () => {
      btn.classList.add('locating');
      // Synchronous: opens the sheet ("Locating you…") and fires
      // getCurrentPosition in the same tap, so the prompt actually appears.
      openLocate({
        layerId: layer.id, config, sheet, btn,
        onZoom: ctx.highlightAndZoom,
        coords: ctx.takeLocateCoords() ?? undefined,
        onClose: () => ctx.dispatchOverlay({ type: 'close' }),
      });
    },
    hide: () => {
      btn.classList.remove('locating');
      closeLocate(sheet);
    },
  };

  btn.onclick = (e) => {
    e.stopPropagation();
    ctx.dispatchOverlay({ type: 'toggle', surface: 'findward' });
  };
}

/** The locate item and sheet and any open popover, gone with the map. */
export function closeToolbar(): void {
  const locateBtn = document.getElementById('map-locate');
  locateBtn?.classList.remove('shown', 'locating');
  const locateSheet = document.getElementById('locate-sheet');
  if (locateSheet) { locateSheet.classList.remove('open'); locateSheet.innerHTML = ''; }
  for (const p of document.querySelectorAll('.map-popover.open')) p.classList.remove('open');
}

// "About this layer": the answer, licence, downloads and (ward maps) the ward
// list, in a left drawer on desktop and a bottom sheet on phones. Opens by
// default on wide screens so the page leads with the answer; the ward list is
// fetched the first time the panel shows.
const ABOUT_OPEN_BY_DEFAULT = '(min-width: 1100px)';

export function wireAboutButton(
  ctx: MapContext, layer: Layer, levelMeta: AboutMeta, heading: LayerHeading, container: HTMLElement,
): void {
  const btn = document.getElementById('map-about') as HTMLButtonElement | null;
  delete ctx.surfaces.about;
  if (!btn) return;
  const panel = document.createElement('aside');
  panel.className = 'about-panel';
  panel.id = 'map-about-panel';
  panel.hidden = true;
  panel.setAttribute('aria-labelledby', 'about-title');
  panel.innerHTML = `<button type="button" class="about-panel__close" aria-label="Close">×</button>` +
    aboutLayerHtml({ layer, meta: levelMeta, heading });
  panel.querySelector('.about-panel__close')?.addEventListener('click', () => ctx.dispatchOverlay({ type: 'close' }));
  const fbLayer = { id: layer.id, title: heading.title };
  askOnDownload(ctx, panel, fbLayer);
  container.appendChild(panel);
  // The usage line and the ward list are fetched the first time the panel shows
  // (closed by default on phones and narrow screens, where many never open it).
  let asked = false;
  ctx.surfaces.about = {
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
      void wireFeedback(panel, fbLayer, ctx.map);
      // Fills only the ward slot: re-rendering the panel would drop the reader's focus.
      fetchWardIndex(layer.id).then((idx) => {
        const slot = panel.querySelector<HTMLElement>('[data-ward-slot]');
        if (!idx || !slot || !panel.isConnected) return;
        slot.innerHTML = wardTableHtml(idx);
        wireWardList(slot, idx.rows, (row) => {
          // On a phone the sheet goes, so the ward shows on the whole map; About reopens as it was.
          if (ctx.isMobileViewport()) ctx.dispatchOverlay({ type: 'close' });
          void ctx.flyToWard(idx, row).then((found) => {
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
    ctx.dispatchOverlay({ type: 'toggle', surface: 'about' });
  };
  if (window.matchMedia(ABOUT_OPEN_BY_DEFAULT).matches && !new URLSearchParams(location.search).has('at')) {
    ctx.dispatchOverlay({ type: 'open', surface: 'about' });
  }
}
