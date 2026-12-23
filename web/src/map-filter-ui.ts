// The layer map's Filter button and panel: reading the filter columns (baked
// stats or a DuckDB probe of the parquet), the "Filtered" pill and count badge,
// and drawing the user's filter on the map. The panel itself is filter.ts,
// loaded on first open; the map comes in through map.ts's MapContext.
import type { Layer } from './catalog';
import { VERBS_ENGINE } from './loading';
import { drawKeyOf, filterColumnsInTiles, filterSummary, keysFilter, matchCountText, type ActiveFilter, type MaplibreFilter } from './filter-where';
import { featureCollectionBounds, type FC } from './validate';
import { asBounds } from './map-bounds';
import { INTERACTIVE_LAYERS } from './map-paint';
import { memoFound } from './memo-retry';
import { usesServerFilter } from '../../shared/large-load.mjs';
import { setToolLabel, type MapContext } from './map-toolbar';
import { fetchNameIndex } from './map-search';

type FilterColumns = {
  columns: import('./filter-schema').Arranged; all: import('./filter-schema').ColumnStats[]; rowCount: number;
};

let filterAbort: AbortController | null = null;
// The fit waiting for the map to settle after the latest filter change: one at a
// time, so typing doesn't stack a fit per keystroke.
let pendingFit: (() => void) | null = null;

// ---------------------------------------------------------------------------
// Filter column loading
// ---------------------------------------------------------------------------

/** The panel's columns, ranked; null when there are none to offer (no stats
 *  file for a large layer, a failed probe, nothing rankable) or the open was replaced. */
async function loadFilterColumns(layer: Layer, signal: AbortSignal, tileKeys: Set<string> | null): Promise<FilterColumns | null> {
  if (!layer.parquet?.url) return null;

  const { arrangeColumns, columnStatsSource, columnsFromBaked } = await import('./filter-schema');
  const { loadBakedStats } = await import('./filter-stats');
  const large = usesServerFilter(layer);
  const [baked, names] = await Promise.all([loadBakedStats(layer.id), fetchNameIndex(layer.id)]);
  const source = columnStatsSource(!!baked, large);
  if (source === 'none') {
    console.warn('no filter stats file for large layer', layer.id); // scripts/bake_filter_stats.py
    return null;
  }

  let columns: import('./filter-schema').ColumnStats[];
  let rowCount: number;
  if (baked) { // source === 'baked'
    rowCount = baked.row_count;
    columns = columnsFromBaked(baked);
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

  const s = names?.search;
  const arranged = arrangeColumns(columns, rowCount, s ? [s.name, ...(s.context ?? []), ...(s.also ?? [])].flat() : [],
    [layer.choropleth?.column ?? '', ...(tileKeys ?? [])]);
  if (!Object.values(arranged).some((list) => list.length)) return null;
  return { columns: arranged, all: columns, rowCount };
}

// ---------------------------------------------------------------------------
// Filter application
// ---------------------------------------------------------------------------

export function applyActiveFilters(
  ctx: MapContext,
  filters: ActiveFilter[],
  mapFilter: MaplibreFilter,
  byKeys = false,
): void {
  const m = ctx.map();
  if (!m) return;
  if (pendingFit) m.off('idle', pendingFit);
  pendingFit = null;
  const padding = ctx.panelAwarePadding();
  // No filter, or a column the tiles don't carry (it can't be drawn): show the
  // whole layer rather than a blank map (the DuckDB count and export still
  // apply the filter).
  if (!filters.length || (!byKeys && !filterColumnsInTiles(filters, ctx.tilePropertyKeys()))) {
    ctx.setDataFilters(null);
    ctx.flyTo(ctx.layerBounds(), { padding, duration: 600 });
    return;
  }
  ctx.setDataFilters(mapFilter);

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
      ctx.flyTo(ctx.layerBounds(), { padding, duration: 600 });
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
// The Filter button, its panel, pill and badge
// ---------------------------------------------------------------------------

// The filter's panel, its "Filtered" pill and the badge on the Filter button,
// gone (a new layer, or the map closing).
function removeFilterUi(btn: HTMLElement | null): void {
  document.querySelector('.filter-panel')?.remove();
  document.querySelector('.filter-pill')?.remove();
  if (btn) delete btn.dataset.filterCount;
  btn?.removeAttribute('aria-label');
}

/** The map closed: stop the open filter's work and take its UI down. */
export function closeFilterUi(): void {
  pendingFit = null;
  filterAbort?.abort();
  filterAbort = null;
  const btn = document.getElementById('map-filter') as HTMLButtonElement | null;
  btn?.classList.remove('shown');
  removeFilterUi(btn);
}

export async function wireFilterButton(ctx: MapContext, layer: Layer) {
  const btn = document.getElementById('map-filter') as HTMLButtonElement | null;
  if (!btn) return;
  filterAbort?.abort();
  filterAbort = new AbortController();
  const signal = filterAbort.signal;

  delete ctx.surfaces.filter;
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
  let drawnByKeys = false; // the filter's columns are not in the tiles: its matches are drawn by their own code or name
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
    if (active.length) applyActiveFilters(ctx, active, activeMapFilter, drawnByKeys);
  };
  pillText.addEventListener('click', (e) => {
    e.stopPropagation();
    ctx.dispatchOverlay({ type: 'open', surface: 'filter' });
  }, { signal });
  pill.querySelector('.filter-pill__clear')!.addEventListener('click', (e) => {
    e.stopPropagation();
    clearFilter();
  }, { signal });

  // The columns are read the first time the panel opens, not with the map: for a
  // layer without baked stats that means DuckDB-WASM and a scan of the parquet.
  // A load that failed or found nothing is not kept: the next press tries again (audit B3).
  const filterColumns = memoFound(
    () => loadFilterColumns(layer, signal, ctx.tilePropertyKeys()),
    (e) => console.warn('filter columns failed for', layer.id, e),
  );

  const resetFilterChrome = () => {
    btn.disabled = false;
    setToolLabel(btn, 'Filter');
    applyActiveFilters(ctx, [], null);
    ctx.flyTo(ctx.layerBounds(), { padding: ctx.fitPadding() });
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
      ctx.notifyOverlayClosed('filter');
      return;
    }

    const { columns, all, rowCount } = result;
    btn.disabled = true;
    setToolLabel(btn, 'Loading…');
    try {
      const { mountFilterPanel } = await import('./filter');
      if (signal.aborted) {
        ctx.notifyOverlayClosed('filter');
        return;
      }
      total = rowCount;
      mountFilterPanel(layer, container, columns, rowCount, {
        onClose: () => {
          hideFilterPanel();
          ctx.notifyOverlayClosed('filter');
        },
        onActiveFiltersChange: (filters, mapFilter) => {
          active = filters;
          activeMapFilter = mapFilter;
          drawnByKeys = false;
          applyActiveFilters(ctx, filters, mapFilter);
          showFilterState();
        },
        drawable: (filters) => filterColumnsInTiles(filters, ctx.tilePropertyKeys()),
        drawKey: () => drawKeyOf(all, rowCount, ctx.tilePropertyKeys()),
        onKeys: (filters, key, values) => {
          if (signal.aborted || !filterPanel() || !active.length) return; // cleared, or another map is open
          activeMapFilter = keysFilter(key, values);
          drawnByKeys = true;
          applyActiveFilters(ctx, filters, activeMapFilter, true);
        },
        onCount: (n) => {
          if (signal.aborted || !filterPanel()) return;
          matched = n;
          showFilterState();
        },
      });
      focusFilterPanel();
      if (ctx.map()) {
        requestAnimationFrame(() => {
          if (ctx.isMobileViewport()) ctx.syncSheetPadding();
          else ctx.flyTo(ctx.layerBounds(), { padding: ctx.panelAwarePadding(), duration: 300 });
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
  ctx.surfaces.filter = {
    btn,
    show: () => { void openFilterPanel(); },
    hide: () => { if (ctx.isMobileViewport() || ctx.activeSurface() === null) hideFilterPanel(); },
  };

  btn.addEventListener(
    'click',
    () => ctx.dispatchOverlay({ type: 'toggle', surface: 'filter' }),
    { signal },
  );
}
