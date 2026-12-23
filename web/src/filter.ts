// Generic FilterPanel: renders one affordance per ranked column (facet chips,
// range inputs, debounced search box, boolean toggle) and maintains an
// ActiveFilter[] that drives both the in-tile MapLibre repaint and the
// DuckDB-WASM count/export queries. Single-state filters short-circuit to a
// pre-baked R2 extract when one exists.

import { inlineLoader, VERBS_ENGINE, VERBS_EXPORT, VERBS_GEOJSON, VERBS_KML, VERBS_COUNT } from './loading';
import { getCatalog, type Layer } from './catalog';
import { confirmKml } from './kml-check';
import { escapeHtml, downloadHref, triggerDownload, fetchWithTimeout, isTimeout } from './util';
import {
  usesServerFilter, exportCapMessage, FILTER_EXPORT_MAX_ROWS, SERVER_SHAPE_EXPORT,
} from '../../shared/large-load.mjs';
import { fmtBytes } from './format-hints';
import { dlProxyUrl } from '../../shared/downloads.mjs';
import { pickAffordance, type Affordance, type Arranged, type ColumnStats } from './filter-schema';
import { columnLabel } from './column-label';
import { atLeast, quickPicks } from './filter-bins';
import { moveActive } from './search-pop';
import {
  amount,
  buildMaplibreFilter,
  escString,
  keySQL,
  UNIQUE,
  whereClause,
  resolveStateCodes,
  typeaheadSQL,
  matchCountText,
  type ActiveFilter,
  type MaplibreFilter,
} from './filter-where';

// DuckDB-WASM (./db, ~47 kB gz) loads the first time the panel counts, suggests or
// exports: the map prefetches this module, and a layer filtered on the server never needs it.
const loadDb = () => import('./db');

/** Past this many matches, a list of them is too much for the map to draw by. */
const MAX_DRAWN = 20_000;

type FilterLayer = Pick<Layer, 'id' | 'parquet' | 'geojson' | 'kml' | 'level' | 'source'>;

export type FilterCallbacks = {
  /** The panel's × : the map hides the panel and keeps the filter. */
  onClose: () => void;
  onActiveFiltersChange?: (filters: ActiveFilter[], mapFilter: MaplibreFilter) => void;
  /** Whether the map's tiles carry every column of the filter. */
  drawable?: (filters: ActiveFilter[]) => boolean;
  /** The tile columns that tell the features apart, to draw the matches by when they do not. */
  drawKey?: () => { cols: string[]; sure: boolean } | null;
  /** The matches' values of those columns. */
  onKeys?: (filters: ActiveFilter[], key: string[], values: string[]) => void;
  /** How many features match the filter, once counted (null while counting or unknown). */
  onCount?: (matched: number | null) => void;
};

export function mountFilterPanel(
  layer: FilterLayer,
  container: HTMLElement,
  columns: Arranged,
  rowCount: number,
  callbacks: FilterCallbacks,
): void {
  // Over LARGE_FILTER_BYTES the API counts and exports; the browser never
  // opens the layer's parquet (shared/large-load.mjs).
  const server = usesServerFilter(layer);
  const firstBtn = server
    ? `<button class="filter-panel__btn filter-panel__btn--primary" data-fmt="csv">
            <span class="fmt">CSV</span><span class="muted">spreadsheets · centre point</span>
          </button>`
    : `<button class="filter-panel__btn filter-panel__btn--primary" data-fmt="parquet">
            <span class="fmt">Parquet</span><span class="muted">analytics · smallest</span>
          </button>`;
  const shapeBtns = server && !SERVER_SHAPE_EXPORT ? '' : `
          <button class="filter-panel__btn" data-fmt="geojson">
            <span class="fmt">GeoJSON</span><span class="muted">QGIS, web</span>
          </button>
          <button class="filter-panel__btn" data-fmt="kml">
            <span class="fmt">KML</span><span class="muted">Google Earth &amp; Maps</span>
          </button>`;
  const hint = server
    ? `This layer is large, so filtering runs on the bharatlas server: the count and exports (up to ${FILTER_EXPORT_MAX_ROWS.toLocaleString('en-IN')} rows) come from there.`
    : 'Filtering runs in your browser. It downloads only the parts of the file your filter needs.';
  const panel = document.createElement('aside');
  panel.className = 'filter-panel';
  panel.id = 'map-filter-panel';
  panel.innerHTML = `
    <header class="filter-panel__head">
      <span class="filter-panel__title" tabindex="-1">Filter &amp; export</span>
      <button class="filter-panel__close" aria-label="Close filter">×</button>
    </header>
    <div class="filter-panel__body">
      <div class="filter-panel__cols" id="filter-cols"></div>
      <div class="filter-panel__foot">
        <div class="filter-panel__row" id="filter-summary">
          <span class="filter-panel__muted">Pick a value to filter and export.</span>
        </div>
        <div class="filter-panel__actions" hidden>
          ${firstBtn}${shapeBtns}
        </div>
        <div class="filter-panel__status" id="filter-status" aria-live="polite"></div>
      </div>
      <p class="filter-panel__hint">${hint}</p>
    </div>
  `;
  container.appendChild(panel);

  const colsEl = panel.querySelector('#filter-cols') as HTMLElement;
  const summary = panel.querySelector('#filter-summary') as HTMLElement;
  const status = panel.querySelector('#filter-status') as HTMLElement;
  const exportBtns = Array.from(panel.querySelectorAll<HTMLButtonElement>('[data-fmt]'));
  const closeBtn = panel.querySelector('.filter-panel__close') as HTMLButtonElement;
  const actionsEl = panel.querySelector('.filter-panel__actions') as HTMLElement;
  const setExportEnabled = (on: boolean) => exportBtns.forEach((b) => (b.disabled = !on));

  // Per-column filter state; null = no filter on that column.
  const filterState = new Map<string, ActiveFilter | null>();

  function getActiveFilters(): ActiveFilter[] {
    return [...filterState.values()].filter((f): f is ActiveFilter => f != null);
  }

  // ───── Live row count (debounced) ─────
  // Tracks the latest filter state so we can ignore stale COUNT results when
  // the user clicks chips faster than DuckDB can answer. engineWarm is also
  // used by the export buttons below — first DuckDB call (count or export)
  // bears the cold start; subsequent ones reuse the warmed runtime.
  let countSeq = 0;
  let countTimer: number | undefined;
  let countLoader: ReturnType<typeof inlineLoader> | undefined;
  let engineWarm = false;

  function notifyChange() {
    countSeq++; // a count or a drawing still under way belongs to the filter before this one
    const active = getActiveFilters();
    const mapFilter = buildMaplibreFilter(active);
    callbacks.onActiveFiltersChange?.(active, mapFilter);
    // No filter, nothing to export: the buttons stay hidden rather than shown disabled
    // (on a phone they took a third of the sheet).
    actionsEl.hidden = !active.length;
    setExportEnabled(true);
    window.clearTimeout(countTimer);
    countLoader?.dismiss();
    countLoader = undefined;
    callbacks.onCount?.(null);
    if (!active.length) {
      summary.innerHTML = `<span class="filter-panel__muted">Pick a value to filter and export.</span>`;
      return;
    }
    summary.innerHTML = `<span class="filter-panel__muted">Counting…</span>`;
    lastPlan = null;
    countTimer = window.setTimeout(() => runRowCount(active), 300);
  }

  // A large layer's latest count and estimated export sizes, so its export
  // can refuse above the caps without asking the server again.
  let lastPlan: ExportPlan | null = null;

  /** The match count, and for a large layer its export plan. The caller keeps
   *  the plan only if this count is still the latest (a stale plan must never
   *  gate a newer filter's export). */
  async function countMatches(active: ActiveFilter[]): Promise<{ n: number; plan: ExportPlan | null }> {
    if (server) {
      const plan = await apiPlan(layer.id, active);
      return { n: plan.total, plan };
    }
    const { query } = await loadDb();
    const rows = await query<{ n: bigint | number }>(
      `SELECT COUNT(*) AS n FROM ${escString(layer.parquet!.url)} WHERE ${whereClause(active)}`,
    );
    return { n: Number(rows[0]?.n ?? 0), plan: null };
  }

  async function runRowCount(active: ActiveFilter[]) {
    if (!layer.parquet?.url) return;
    const mySeq = ++countSeq;
    const warm = engineWarm || server;
    countLoader = inlineLoader(summary, warm ? VERBS_COUNT : VERBS_ENGINE);
    const warmTimer = !warm
      ? window.setTimeout(() => countLoader?.setVerbs(VERBS_COUNT), 8000)
      : undefined;
    try {
      const { n, plan } = await countMatches(active);
      window.clearTimeout(warmTimer);
      if (mySeq !== countSeq) return;
      lastPlan = plan;
      countLoader?.dismiss();
      countLoader = undefined;
      engineWarm = true;
      summary.innerHTML = `<span><strong>${matchCountText(n, rowCount)}</strong> match.</span>`;
      callbacks.onCount?.(n);
      if (n > 0 && callbacks.drawable && !callbacks.drawable(active)) await drawMatches(active, n, () => mySeq === countSeq);
    } catch (e) {
      window.clearTimeout(warmTimer);
      if (mySeq !== countSeq) return;
      countLoader?.dismiss();
      countLoader = undefined;
      summary.innerHTML = `<span class="filter-panel__muted">Filter active. (count unavailable)</span>`;
    }
  }

  // A column the map's tiles leave out: find which features match, and draw them by a column the tiles do have.
  let keyTells: boolean | undefined; // whether the key columns together tell the features apart, asked once
  async function drawMatches(active: ActiveFilter[], n: number, current: () => boolean): Promise<void> {
    const key = server || n > MAX_DRAWN ? null : callbacks.drawKey?.() ?? null;
    if (key) {
      try {
        const { query } = await loadDb();
        const from = `FROM ${escString(layer.parquet!.url)}`;
        const k = keySQL(key.cols);
        keyTells ??= key.sure || (await query<{ s: number }>(`SELECT count(DISTINCT ${k}) / count(*) AS s ${from}`))[0].s > UNIQUE;
        if (keyTells) {
          const rows = await query<{ k: string }>(`SELECT DISTINCT ${k} AS k ${from} WHERE ${whereClause(active)}`);
          if (current() && rows.length) callbacks.onKeys?.(active, key.cols, rows.map((r) => String(r.k)));
          return;
        }
      } catch { /* said below: the map shows the whole layer */ }
    }
    if (current()) summary.insertAdjacentHTML('beforeend', '<p class="filter-panel__muted">The map cannot show this filter, so it shows the whole layer. The count and the download do use it.</p>');
  }

  const addField = (into: HTMLElement, col: ColumnStats): void => {
    const aff = pickAffordance(col, rowCount);
    if (aff.kind === 'drop') return;
    const field = renderField(col, aff, (filter) => {
      filterState.set(col.name, filter);
      notifyChange();
    }, server ? undefined : layer.parquet?.url); // no typeahead scan for a large layer
    into.appendChild(field);
  };
  for (const [title, cols] of [['Find by name', columns.find], ['Narrow by group', columns.groups], ['Narrow by amount', columns.amounts]] as const) {
    if (!cols.length) continue;
    const section = document.createElement('section');
    section.className = 'filter-section';
    section.innerHTML = `<h3 class="filter-section__title">${title}</h3>`;
    cols.forEach((c) => addField(section, c));
    colsEl.appendChild(section);
  }
  if (columns.more.length) colsEl.appendChild(moreFilters(columns.more, addField));

  closeBtn.addEventListener('click', () => callbacks.onClose());

  // Pre-baked R2 extracts manifest — used only for the state-filter fast
  // path (one IN on a state column with one value). Lazy-fetched.
  let extracts: Record<string, Record<string, { url: string; bytes: number }>> = {};
  let stateNameToCode = new Map<string, number>();
  getCatalog()
    .then((c) => {
      extracts = (layer.level ? c.extracts?.[layer.level] : undefined) || {};
      if (c.states) {
        stateNameToCode = new Map(c.states.map((s) => [s.name.toLowerCase(), s.code]));
      }
    })
    .catch(() => {});

  // Warm DuckDB-WASM in the background — masks the cold start when the
  // user clicks an export button.
  if (!server) loadDb().then((db) => db.getDb()).catch(() => {});

  /** Large layer: check the count against the cap, then let the browser
   *  stream /export straight to a file (no copy of the rows in the tab). */
  async function serverExport(fmt: ExportFmt, active: ActiveFilter[]) {
    let plan = lastPlan;
    if (!plan) {
      try {
        // Not cached: the filter may change before this answer arrives.
        plan = await apiPlan(layer.id, active);
      } catch (e) {
        status.innerHTML = `<span class="filter-panel__err">Export failed: ${escapeHtml(String((e as Error).message))}</span>`;
        return;
      }
    }
    const n = plan.total;
    const refusal = overCapMessage(n, plan.estimated_bytes[fmt], fmt, active, !!layer.geojson?.url?.endsWith('.zip'), plan.shape_bytes);
    if (refusal) {
      status.innerHTML = `<span class="filter-panel__err">${escapeHtml(refusal)}</span>`;
      return;
    }
    const filename = `${layer.id}.${fmt}`;
    if (fmt === 'kml' && !(await confirmKml({ bytes: plan.estimated_bytes.kml ?? null, rows: n }))) { status.innerHTML = '<span class="filter-panel__ok">Not downloaded.</span>'; return; }
    downloadHref(`/api/v1/layers/${encodeURIComponent(layer.id)}/export?format=${fmt}&filter=${filterParam(active)}`, filename);
    status.innerHTML = `<span class="filter-panel__ok">Downloading ${escapeHtml(filename)} (${n.toLocaleString('en-IN')} rows) from the server.</span>`;
  }

  exportBtns.forEach((btn) => {
    btn.addEventListener('click', async () => {
      const active = getActiveFilters();
      if (!active.length) return;
      const fmt = btn.dataset.fmt as 'parquet' | 'geojson' | 'kml' | 'csv';

      // Pre-baked R2 fast path: skip DuckDB entirely when the user picked
      // exactly one state (single value on a known state column) and a
      // matching bake exists.
      const stateCodes = resolveStateCodes(active, stateNameToCode);
      if (stateCodes.length === 1) {
        const code = stateCodes[0];
        const bake = extracts[String(code)]?.[fmt];
        if (bake?.url) {
          if (fmt === 'kml' && !(await confirmKml({ bytes: bake.bytes ?? null, rows: null }))) { status.innerHTML = '<span class="filter-panel__ok">Not downloaded.</span>'; return; }
          const fn = `${layer.id}__state${code}.${fmt}`;
          downloadHref(dlProxyUrl(bake.url, fmt), fn);
          status.innerHTML = `<span class="filter-panel__ok">Downloaded ${escapeHtml(fn)} (${fmtBytes(bake.bytes)}, pre-baked).</span>`;
          return;
        }
      }

      if (server) {
        setExportEnabled(false); // a double tap must not start two exports
        try {
          await serverExport(fmt as ExportFmt, active);
        } finally {
          setExportEnabled(true);
        }
        return;
      }

      // Generic path: build WHERE via filter-where.ts and run DuckDB export.
      const parquetUrl = layer.parquet!.url;
      const where = whereClause(active);
      const filename = `${layer.id}.${fmt}`;
      const verbs = fmt === 'geojson' ? VERBS_GEOJSON : fmt === 'kml' ? VERBS_KML : VERBS_EXPORT;
      setExportEnabled(false);
      const loader = inlineLoader(status, engineWarm ? verbs : VERBS_ENGINE);
      const warmTimer = !engineWarm
        ? window.setTimeout(() => loader.setVerbs(verbs), 8000)
        : undefined;
      try {
        const { exportFilteredParquet, exportFilteredGeoJSON, exportFilteredKML } = await loadDb();
        let blob: Blob;
        if (fmt === 'parquet') {
          const select = `SELECT * FROM ${escString(parquetUrl)} WHERE ${where}`;
          blob = await exportFilteredParquet(select, filename.replace(/\.parquet$/, ''));
        } else if (fmt === 'geojson') {
          blob = await exportFilteredGeoJSON(parquetUrl, where);
        } else {
          blob = await exportFilteredKML(parquetUrl, where, filename);
        }
        clearTimeout(warmTimer);
        loader.dismiss();
        if (fmt === 'kml' && !(await confirmKml({ bytes: blob.size, rows: null }))) { status.innerHTML = '<span class="filter-panel__ok">Not downloaded.</span>'; return; }
        triggerDownload(blob, filename);
        engineWarm = true;
        countDownload(layer, fmt);
        status.innerHTML = `<span class="filter-panel__ok">Downloaded ${escapeHtml(filename)} (${fmtBytes(blob.size)}).</span>`;
      } catch (e) {
        clearTimeout(warmTimer);
        loader.dismiss();
        status.innerHTML = `<span class="filter-panel__err">Export failed: ${escapeHtml(String((e as Error).message))}</span>`;
      } finally {
        setExportEnabled(true);
      }
    });
  });
}

/** Count a filtered export against the same layer + format counter the
 *  download links use (the format's own file, so versioned keys count right).
 *  redirect:'manual' stops at the counter's 302 instead of fetching the file. */
function countDownload(layer: FilterLayer, fmt: 'parquet' | 'geojson' | 'kml' | 'csv'): void {
  if (fmt === 'csv') return; // no CSV file to count against
  const url = layer[fmt]?.url;
  if (!url) return;
  fetch(dlProxyUrl(url, fmt), { redirect: 'manual', keepalive: true }).catch(() => {});
}

// ───── Server path (layers over LARGE_FILTER_BYTES) ─────

function filterParam(active: ActiveFilter[]): string {
  return encodeURIComponent(JSON.stringify(active));
}

type ExportFmt = 'geojson' | 'kml' | 'csv';
type ExportPlan = { total: number; estimated_bytes: Record<ExportFmt, number>; shape_bytes?: number };

/** The match count and each format's estimated export size, from
 *  /api/v1/layers/{id}/export?estimate=1 (reads only the filter columns). */
async function apiPlan(layerId: string, active: ActiveFilter[]): Promise<ExportPlan> {
  const r = await fetchWithTimeout(`/api/v1/layers/${encodeURIComponent(layerId)}/export?estimate=1&filter=${filterParam(active)}`);
  // A gateway's HTML error page is not JSON: read it as no answer, not "Unexpected token <".
  const body = (await r.json().catch((e: unknown) => {
    if (isTimeout(e)) throw e;
    return {};
  })) as { data?: ExportPlan; error?: unknown };
  if (r.ok && typeof body.data?.total === 'number') return body.data;
  throw new Error(typeof body.error === 'string' && body.error ? body.error : "The server couldn't answer. Try again.");
}

/** Above an export cap: what to say instead of exporting, the API's 400 word
 *  for word (shared exportCapMessage); null when the export may go ahead.
 *  A single value on one column of a layer split per state (its GeoJSON is a
 *  zip of state files) points to that zip. */
export function overCapMessage(
  n: number, bytes: number, fmt: ExportFmt, active: ActiveFilter[], perStateZips: boolean, shapeBytes = 0,
): string | null {
  const one = active.length === 1 && active[0].kind === 'in' && active[0].values.length === 1;
  const instead = perStateZips && one
    ? 'For a whole state, download the per-state zip (GeoJSON, KML or shapefile) from the layer\'s files; or narrow the filter.'
    : 'Narrow the filter, or download the whole layer from its files.';
  return exportCapMessage({ n, bytes, fmt, shapeBytes, instead });
}

// ───── Per-affordance renderers ─────

function renderField(
  col: ColumnStats,
  aff: Affordance,
  onChange: (filter: ActiveFilter | null) => void,
  parquetUrl?: string,
): HTMLElement {
  const field = document.createElement('div');
  field.className = 'filter-panel__field';
  field.dataset.col = col.name;
  field.dataset.kind = aff.kind;

  const label = document.createElement('span');
  label.className = 'filter-panel__label';
  label.textContent = columnLabel(col.name);
  label.title = `${col.name} in the data`;
  field.appendChild(label);

  if (aff.kind === 'facet') field.appendChild(renderFacet(col, aff, onChange));
  else if (aff.kind === 'range') field.appendChild(renderRange(col, aff, onChange));
  else if (aff.kind === 'search') field.appendChild(renderSearch(col, onChange, parquetUrl));
  else if (aff.kind === 'boolean') field.appendChild(renderBoolean(col, onChange));
  else if (aff.kind === 'code') field.appendChild(renderCode(col, onChange));
  else if (aff.kind === 'date') field.appendChild(renderDate(col, aff, onChange));
  return field;
}

/** Chips shown before "N more": the commonest values. */
const CHIPS_SHOWN = 8;

function renderFacet(
  col: ColumnStats,
  aff: Extract<Affordance, { kind: 'facet' }>,
  onChange: (filter: ActiveFilter | null) => void,
): HTMLElement {
  const wrap = document.createElement('div');
  wrap.className = 'filter-chips';
  const selected = new Set<string>();
  for (const { v, n, label } of aff.values) {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'filter-chip';
    chip.dataset.value = String(v);
    chip.setAttribute('aria-pressed', 'false');
    chip.innerHTML =
      `<span class="filter-chip__v">${escapeHtml(label ?? String(v))}</span>` +
      `<span class="filter-chip__n">${n.toLocaleString('en-IN')}</span>`;
    chip.addEventListener('click', () => {
      const key = String(v);
      if (selected.has(key)) selected.delete(key);
      else selected.add(key);
      setPressed(chip, selected.has(key));
      const values = aff.values.map((x) => x.v).filter((x) => selected.has(String(x)));
      onChange(values.length ? { col: col.name, kind: 'in', values } : null);
    });
    wrap.appendChild(chip);
  }
  if (aff.values.length > CHIPS_SHOWN + 2) { // a short list is shown whole
    const rest = [...wrap.children].slice(CHIPS_SHOWN) as HTMLElement[];
    rest.forEach((el) => { el.hidden = true; });
    const more = document.createElement('button');
    more.type = 'button';
    more.className = 'filter-chip filter-chip--more';
    more.textContent = `${rest.length} more`;
    more.addEventListener('click', () => {
      rest.forEach((el) => { el.hidden = false; });
      more.remove();
      rest[0].focus();
    });
    wrap.appendChild(more);
  }
  return wrap;
}

/** A number box or a date box. */
function box(label: string, type: 'number' | 'date' | 'text', placeholder: string): HTMLInputElement {
  const i = document.createElement('input');
  i.type = type;
  if (type === 'number') i.step = 'any';
  i.placeholder = placeholder;
  i.className = 'filter-range__input';
  i.setAttribute('aria-label', label);
  return i;
}

/** "From [ ] to [ ]". */
function fromTo(from: HTMLInputElement, to: HTMLInputElement): HTMLElement {
  const wrap = document.createElement('div');
  wrap.className = 'filter-range';
  const word = (t: string) => Object.assign(document.createElement('span'), { className: 'filter-range__sep', textContent: t });
  wrap.replaceChildren(word('From'), from, word('to'), to);
  return wrap;
}

function renderRange(
  col: ColumnStats,
  aff: Extract<Affordance, { kind: 'range' }>,
  onChange: (filter: ActiveFilter | null) => void,
): HTMLElement {
  const name = columnLabel(col.name);
  const wrap = document.createElement('div');
  const minI = box(`${name}, from`, 'number', amount(aff.min));
  const maxI = box(`${name}, to`, 'number', amount(aff.max));
  const { bins } = aff;
  let paint = (): void => {};
  const update = () => {
    const min = minI.value === '' ? undefined : Number(minI.value);
    const max = maxI.value === '' ? undefined : Number(maxI.value);
    paint();
    onChange(min == null && max == null ? null : { col: col.name, kind: 'range', min, max });
  };
  if (bins && bins.counts.length > 1) {
    // The shape of the data, and a slider that steps along it: "this much or more".
    const top = Math.max(...bins.counts);
    const say = document.createElement('p');
    say.className = 'filter-amount__say';
    const bars = document.createElement('div');
    bars.className = 'filter-amount__bars';
    bars.setAttribute('aria-hidden', 'true');
    bars.innerHTML = bins.counts.map((n) => `<i style="height:${n ? Math.max(4, Math.round((n / top) * 100)) : 0}%"></i>`).join('');
    const slider = document.createElement('input');
    slider.type = 'range';
    slider.min = '0';
    slider.max = String(bins.counts.length - 1);
    slider.value = '0';
    slider.className = 'filter-amount__slider';
    slider.setAttribute('aria-label', `${name}, at least`);
    const picks = document.createElement('div');
    picks.className = 'filter-amount__picks';
    const set = (i: number): void => {
      slider.value = String(i);
      minI.value = i ? String(bins.edges[i]) : '';
      update();
    };
    const buttons = quickPicks(bins).map(({ label, i }) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'filter-bool__btn';
      b.textContent = label;
      b.addEventListener('click', () => set(i));
      picks.appendChild(b);
      return { b, i };
    });
    paint = () => {
      const from = minI.value === '' ? 0 : Number(minI.value);
      const at = Math.max(0, bins.edges.slice(0, -1).filter((e) => e <= from).length - 1);
      const on = minI.value !== '';
      slider.value = String(on ? at : 0);
      const text = on ? `${amount(from)} or more` : 'Any amount';
      slider.setAttribute('aria-valuetext', text);
      say.textContent = on && from === bins.edges[at] ? `${text}: ${atLeast(bins, at).toLocaleString('en-IN')} in the whole layer` : text;
      [...bars.children].forEach((el, k) => el.classList.toggle('is-off', on && k < at));
      buttons.forEach(({ b, i }) => setPressed(b, i === 0 ? !on : on && from === bins.edges[i]));
    };
    slider.addEventListener('input', () => set(Number(slider.value)));
    wrap.replaceChildren(say, bars, slider, picks);
    paint();
  }
  minI.addEventListener('input', update);
  maxI.addEventListener('input', update);
  wrap.appendChild(fromTo(minI, maxI));
  return wrap;
}

function renderDate(
  col: ColumnStats,
  aff: Extract<Affordance, { kind: 'date' }>,
  onChange: (filter: ActiveFilter | null) => void,
): HTMLElement {
  const name = columnLabel(col.name);
  const day = (ms: number) => new Date(ms).toISOString().slice(0, 10);
  const [from, to] = [box(`${name}, from`, 'date', ''), box(`${name}, to`, 'date', '')];
  for (const i of [from, to]) { i.min = day(aff.min); i.max = day(aff.max); }
  const update = () => {
    const min = Number.isFinite(from.valueAsNumber) ? from.valueAsNumber : undefined;
    const max = Number.isFinite(to.valueAsNumber) ? to.valueAsNumber + 86_399_999 : undefined; // the whole of that day
    onChange(min == null && max == null ? null : { col: col.name, kind: 'range', min, max });
  };
  from.addEventListener('input', update);
  to.addEventListener('input', update);
  return fromTo(from, to);
}

/** A code people know: the exact code, or a few with commas between. */
function renderCode(col: ColumnStats, onChange: (filter: ActiveFilter | null) => void): HTMLElement {
  const i = box(`${columnLabel(col.name)}, exact`, 'text', col.min != null ? `Exact code, such as ${col.min || col.max}` : 'Exact code');
  i.autocomplete = 'off';
  i.addEventListener('input', () => {
    const typed = i.value.split(',').map((v) => v.trim()).filter(Boolean);
    const values = typed.map((v) => (col.type !== 'string' && /^-?\d+(\.\d+)?$/.test(v) ? Number(v) : v));
    onChange(values.length ? { col: col.name, kind: 'in', values } : null);
  });
  return i;
}

/** Every other column with a control, drawn when asked for: a layer can have hundreds. */
const MORE_SHOWN = 30;
function moreFilters(cols: ColumnStats[], addField: (into: HTMLElement, col: ColumnStats) => void): HTMLElement {
  const box = document.createElement('details');
  box.className = 'filter-more';
  box.innerHTML = `<summary class="filter-more__summary">More filters (${cols.length.toLocaleString('en-IN')})</summary><div class="filter-more__body"></div>`;
  const body = box.lastElementChild as HTMLElement;
  const fields = new Map<ColumnStats, HTMLElement>();
  const list = document.createElement('div');
  list.className = 'filter-section';
  const note = document.createElement('p');
  note.className = 'filter-panel__muted filter-more__note';
  const show = (typed: string): void => {
    const q = typed.trim().toLowerCase();
    const match = cols.filter((c) => !q || c.name.toLowerCase().includes(q) || columnLabel(c.name).toLowerCase().includes(q));
    for (const c of match.slice(0, MORE_SHOWN)) {
      if (!fields.has(c)) { addField(list, c); fields.set(c, list.lastElementChild as HTMLElement); }
    }
    const on = new Set(match.slice(0, MORE_SHOWN));
    fields.forEach((el, c) => { el.hidden = !on.has(c); });
    note.textContent = !match.length ? 'No column has that name.'
      : match.length > MORE_SHOWN ? `${(match.length - MORE_SHOWN).toLocaleString('en-IN')} more. Type part of a name to find one.` : '';
  };
  box.addEventListener('toggle', () => {
    if (!box.open || body.childElementCount) return;
    if (cols.length > 10) {
      const find = document.createElement('input');
      find.type = 'search';
      find.className = 'filter-search';
      find.placeholder = 'Find a column';
      find.setAttribute('aria-label', 'Find a column');
      find.addEventListener('input', () => show(find.value));
      body.appendChild(find);
    }
    body.appendChild(list);
    body.appendChild(note);
    show('');
  });
  return box;
}

let typeaheadIds = 0;

function renderSearch(
  col: ColumnStats,
  onChange: (filter: ActiveFilter | null) => void,
  parquetUrl?: string,
): HTMLElement {
  const wrap = document.createElement('div');
  wrap.className = 'filter-typeahead';
  wrap.style.position = 'relative';
  const listId = `filter-typeahead-${++typeaheadIds}`;

  const input = document.createElement('input');
  input.type = 'search';
  input.placeholder = `Type to search ${col.distinct.toLocaleString('en-IN')}`;
  input.className = 'filter-search';
  input.autocomplete = 'off';
  input.setAttribute('aria-label', `${columnLabel(col.name)}, search`);
  input.setAttribute('role', 'combobox');
  input.setAttribute('aria-autocomplete', 'list');
  input.setAttribute('aria-controls', listId);
  input.setAttribute('aria-expanded', 'false');
  wrap.appendChild(input);

  const list = document.createElement('ul');
  list.className = 'filter-typeahead__list';
  list.id = listId;
  list.setAttribute('role', 'listbox');
  list.setAttribute('aria-label', `${columnLabel(col.name)} suggestions`);
  wrap.appendChild(list);

  // The highlighted suggestion (arrow keys), -1 for none.
  let active = -1;
  const options = () => Array.from(list.querySelectorAll<HTMLLIElement>('[role="option"]'));
  const setList = (values: string[]) => {
    list.replaceChildren(...values.map((v, i) => {
      const li = document.createElement('li');
      li.className = 'filter-typeahead__item';
      li.id = `${listId}-${i}`;
      li.setAttribute('role', 'option');
      li.setAttribute('aria-selected', 'false');
      li.textContent = v;
      li.addEventListener('mousedown', (e) => {
        e.preventDefault();
        pick(v);
      });
      return li;
    }));
    active = -1;
    input.removeAttribute('aria-activedescendant');
    input.setAttribute('aria-expanded', String(values.length > 0));
  };

  // Suggestions in flight belong to the text that asked: any change cancels them.
  let timer: number | undefined;
  let abortCtrl: AbortController | null = null;
  const cancelSuggestions = () => {
    window.clearTimeout(timer);
    abortCtrl?.abort();
  };

  const clearBtn = document.createElement('button');
  clearBtn.type = 'button';
  clearBtn.className = 'filter-typeahead__clear';
  clearBtn.textContent = '×';
  clearBtn.setAttribute('aria-label', `Clear ${columnLabel(col.name)} search`);
  clearBtn.style.display = 'none';
  clearBtn.addEventListener('click', () => {
    cancelSuggestions();
    input.value = '';
    clearBtn.style.display = 'none';
    setList([]);
    onChange(null);
  });
  wrap.appendChild(clearBtn);

  function pick(value: string) {
    cancelSuggestions();
    input.value = value;
    clearBtn.style.display = '';
    setList([]);
    onChange({ col: col.name, kind: 'search', q: value });
  }

  input.addEventListener('input', () => {
    cancelSuggestions();
    const q = input.value.trim();
    clearBtn.style.display = q ? '' : 'none';

    if (!q) {
      setList([]);
      onChange(null);
      return;
    }

    // Fire the filter immediately for map feedback
    onChange({ col: col.name, kind: 'search', q });

    // Typeahead: query DuckDB for matching values (debounced)
    if (!parquetUrl) return;
    timer = window.setTimeout(async () => {
      // This request's own controller: a newer keystroke aborts it, so stale rows never land.
      const ctrl = (abortCtrl = new AbortController());
      try {
        const { query } = await loadDb();
        const rows = await query<{ v: string }>(typeaheadSQL(parquetUrl, col.name, q));
        if (ctrl.signal.aborted) return;
        setList(rows.map((r) => String(r.v)));
      } catch { /* query failed — degrade to plain search */ }
    }, 250);
  });

  // Arrow keys move through the suggestions, Enter picks one, Escape closes them.
  input.addEventListener('keydown', (e) => {
    const opts = options();
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (!opts.length) return;
      e.preventDefault();
      active = moveActive(active, e.key, opts.length);
      opts.forEach((o, i) => o.setAttribute('aria-selected', String(i === active)));
      input.setAttribute('aria-activedescendant', opts[active].id);
    } else if (e.key === 'Enter' && active >= 0 && opts[active]) {
      e.preventDefault();
      pick(opts[active].textContent ?? '');
    } else if (e.key === 'Escape' && opts.length) {
      e.stopPropagation(); // close the suggestions, not the panel
      setList([]);
    }
  });

  input.addEventListener('blur', () => {
    setTimeout(() => setList([]), 200);
  });

  return wrap;
}

/** Yes or No on a column that says it its own way (1, yes, Y): matched by the data's own word. */
export function yesNoFilter(col: ColumnStats, yes: boolean): ActiveFilter {
  const own = col.type === 'bool' ? undefined
    : col.topValues?.find(({ v }) => /^(1|true|yes|y)$/i.test(String(v).trim()) === yes)?.v;
  return own === undefined ? { col: col.name, kind: 'bool', v: yes } : { col: col.name, kind: 'in', values: [own] };
}

function renderBoolean(
  col: ColumnStats,
  onChange: (filter: ActiveFilter | null) => void,
): HTMLElement {
  const wrap = document.createElement('div');
  wrap.className = 'filter-bool';
  let current: boolean | null = null;
  const buttons: HTMLButtonElement[] = [];
  for (const [label, v] of [['Yes', true], ['No', false]] as Array<[string, boolean]>) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = label;
    btn.className = 'filter-bool__btn';
    btn.setAttribute('aria-pressed', 'false');
    btn.addEventListener('click', () => {
      current = current === v ? null : v;
      buttons.forEach((b, i) => setPressed(b, current === (i === 0)));
      onChange(current == null ? null : yesNoFilter(col, current));
    });
    buttons.push(btn);
    wrap.appendChild(btn);
  }
  return wrap;
}

// ───── Tiny utilities ─────

/** A toggle's look and its state for assistive tech, together. */
function setPressed(btn: HTMLElement, on: boolean): void {
  btn.classList.toggle('is-active', on);
  btn.setAttribute('aria-pressed', String(on));
}

