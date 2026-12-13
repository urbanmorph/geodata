// The owner's Review tab: every record fetched once and filtered in memory, the
// status-coloured map layer linked to the list, the on-map tooltip, and one
// point's detail with approve / reject / edit / delete and its photo notes.
import maplibregl from 'maplibre-gl';
import { apiJson, ApiError } from '../api';
import { recordUrl } from '../map-path';
import { type Field } from '../schema/validate-record';
import { representativeCoord } from '../geo/admin-ctx';
import { statusOf, filterByStatus, countsOf, popupActions, recordWho, recordVia, recordWhen, recordPlace, withStatus, withoutRecord, withAiReview, withRecord, seenBatches, revOf, rowsToShow, reviewSignature } from '../review';
import { focusSheet, SHEET_TITLE } from '../sheet-focus';
import { escapeHtml, plural } from '../util';
import { toast } from '../toast';
import { confirmTwice, busy } from '../buttons';
import { setPressed } from '../form-fields';
import { pickNearest } from '../pick-nearest';
import { modeOf } from '../schema/modes';
import { authedSrc, releasePhotos, openViewer } from '../photos/widget';
import { aiNotesHtml, type Notes } from '../review-ai';
import { manageSheet, renderManageTab } from './manage';
import { ACCENT, type Counts, type Feature, type Meta, S, allRecords, nounFor } from '../app-state';
import { addShapeLayers, fitToFeatures } from '../map-view';
import { sheetHtml } from '../sheet';
import { visibleFields } from '../schema/hidden';

const TAP_PX = 14; // a tap counts for a point this close (fingertip, not cursor)
let reviewFeats: Feature[] = [];               // the current filter's rows (a slice of allFeats)
let allFeats: Feature[] = [];                  // every record, fetched once; chips filter this in memory
let reviewLoaded = false;                      // is allFeats fresh? (invalidated on moderate/delete/import/add)
let reviewGen = 0;                             // bumps on invalidation, so a stale in-flight fetch is discarded
let lastReviewFetch = 0;                        // Date.now() of the last records fetch (throttles revalidation)

// A local record change invalidates the cache AND advances the generation, so a
// records fetch already in flight won't overwrite the cache with pre-change data.
export function invalidateReview(): void { reviewLoaded = false; reviewGen++; }
let reviewMarker: maplibregl.Marker | undefined; // highlight on the map during review
let selectedIdx: number | null = null;         // the linked map<->list selection
let recordPopup: maplibregl.Popup | undefined; // the on-map attribute tooltip

// ── linked map <-> list (admin review) ───────────────────────────────────
// The review features get their own clickable, status-coloured layer keyed to the
// list rows, so clicking a marker highlights + scrolls its entry (and pops a
// tooltip), and clicking a row flies to and highlights the marker.
const STATUS_COLOR = ['match', ['get', 'status'], 'pending', '#d97706', 'rejected', '#dc2626', ACCENT] as maplibregl.ExpressionSpecification;

function reviewFC(): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: reviewFeats.map((f, idx) => ({
      type: 'Feature',
      id: idx, // numeric id so feature-state (the selection highlight) works
      geometry: f.geometry as GeoJSON.Geometry,
      properties: { idx, status: statusOf(f) },
    })),
  };
}

// Draw / update the review layer from reviewFeats. Safe to call before the style
// loads (it no-ops, and the map-load handler calls it again) or repeatedly.
export function syncReviewLayer(): void {
  if (!S.map.isStyleLoaded()) return;
  const src = S.map.getSource('review') as maplibregl.GeoJSONSource | undefined;
  if (src) { src.setData(reviewFC()); return; }
  S.map.addSource('review', { type: 'geojson', data: reviewFC() });
  addShapeLayers('review',
    { 'fill-color': STATUS_COLOR, 'fill-opacity': ['case', ['boolean', ['feature-state', 'sel'], false], 0.3, 0.12] },
    { 'line-color': STATUS_COLOR, 'line-width': ['case', ['boolean', ['feature-state', 'sel'], false], 4, 2] });
  S.map.addLayer({
    id: 'review-pt', type: 'circle', source: 'review', filter: ['==', '$type', 'Point'],
    paint: {
      'circle-radius': ['case', ['boolean', ['feature-state', 'sel'], false], 9, 6],
      'circle-color': STATUS_COLOR,
      'circle-stroke-color': '#ffffff',
      'circle-stroke-width': ['case', ['boolean', ['feature-state', 'sel'], false], 3, 2],
    },
  });
  // One tap handler with a finger-sized radius: the nearest point within TAP_PX,
  // else a line or area under the tap (points win, being the hardest to hit).
  S.map.on('click', (e) => {
    const { x, y } = e.point;
    const near = S.map.queryRenderedFeatures([[x - TAP_PX, y - TAP_PX], [x + TAP_PX, y + TAP_PX]], { layers: ['review-pt', 'review-fill', 'review-line'] });
    const pts = near.filter((f) => f.layer.id === 'review-pt').map((f) => {
      const s = S.map.project((f.geometry as GeoJSON.Point).coordinates as [number, number]);
      return { idx: f.properties.idx as number, x: s.x, y: s.y };
    });
    const idx = pickNearest(pts, e.point, TAP_PX) ?? (near.find((f) => f.layer.id !== 'review-pt')?.properties.idx as number | undefined);
    if (typeof idx === 'number') selectFromMap(idx);
  });
  for (const id of ['review-pt', 'review-fill', 'review-line']) {
    S.map.on('mouseenter', id, () => { S.map.getCanvas().style.cursor = 'pointer'; });
    S.map.on('mouseleave', id, () => { S.map.getCanvas().style.cursor = ''; });
  }
}

// Set (or clear, with null) the map-side selection highlight via feature-state.
function selectReviewFeature(idx: number | null): void {
  if (S.map.getSource('review')) {
    if (selectedIdx !== null) S.map.removeFeatureState({ source: 'review', id: selectedIdx }, 'sel');
    if (idx !== null) S.map.setFeatureState({ source: 'review', id: idx }, { sel: true });
  }
  selectedIdx = idx;
}

export function clearSelection(): void {
  recordPopup?.remove();
  recordPopup = undefined;
  selectReviewFeature(null);
  clearRowSelection();
}

// The on-map attribute tooltip for a record. It carries the record's moderation
// actions inline (approve / reject / open) so an admin with hundreds of points
// can pan, tap a marker, and act on just that one — no list scrolling. "Open"
// drops into the full detail sheet (edit / delete / every attribute).
function showRecordPopup(idx: number, coord: [number, number]): void {
  const f = reviewFeats[idx];
  if (!f) return;
  const p = f.properties as { _status?: string; [k: string]: unknown };
  const st = p._status || 'published';
  const rows = attrRowsHtml(p, 'pop-attr');
  const actions = popupActions(st)
    .map((a) => `<button type="button" class="pop-btn ${a.cls}" data-act="${a.act}">${escapeHtml(a.label)}</button>`)
    .join('');
  const html = `<div class="pop">
      <div class="pop-head"><strong>${escapeHtml(cardTitle(p))}</strong><span class="badge badge--${st}">${st}</span></div>
      <div class="pop-attrs">${rows || '<p class="hint" style="margin:0">No fields on this map.</p>'}</div>
      <div class="pop-actions">${actions}</div>
    </div>`;
  recordPopup?.remove();
  recordPopup = new maplibregl.Popup({ closeOnClick: false, maxWidth: '280px', offset: 14, className: 'record-popup' })
    .setLngLat(coord).setHTML(html).addTo(S.map);
  recordPopup.getElement()?.querySelectorAll<HTMLButtonElement>('.pop-actions .pop-btn').forEach((b) => {
    const act = b.dataset.act!;
    // Disabled while its request runs, so a second tap doesn't send it again.
    b.addEventListener('click', () => (act === 'open' ? openReview(idx) : void busy(b, () => moderateFromMap(String(f.id), act), true)));
  });
  recordPopup.on('close', () => { if (selectedIdx === idx) clearSelection(); });
}

// Moderate one record, sending the version (rev) the owner was shown: a point
// edited since is refused (409) with its current version, which replaces the
// cached one (onNewer then shows it). Errors surface as a toast.
async function moderateShown(id: string, status: string, onNewer: () => void): Promise<boolean> {
  const rev = revOf(allFeats.find((x) => String(x.id) === id) ?? { properties: {} });
  try {
    await apiJson(`/records/${id}/moderate`, S.ctx.token, { method: 'POST', body: JSON.stringify({ status, rev }) });
    patchReview(withStatus(allFeats, id, status));
    return true;
  } catch (e) {
    if (tookNewerVersion(e)) onNewer();
    else toast((e as Error).message, 'error');
    return false;
  }
}

/** A refusal because the point changed since it was shown (409 with the point
 *  as it is now): the cache takes the new version and the owner is told. */
function tookNewerVersion(e: unknown): boolean {
  const rec = e instanceof ApiError && e.status === 409 ? (e.body.record as Feature | undefined) : undefined;
  if (!rec) return false;
  patchReview(withRecord(allFeats, rec));
  toast((e as Error).message, 'error');
  return true;
}

// Moderate a record straight from its map tooltip, then repaint in place and stay
// on the map (the fast field-review path).
async function moderateFromMap(id: string, status: string): Promise<void> {
  if (await moderateShown(id, status, refreshReviewSurfaces)) {
    toast(status === 'published' ? 'Approved ✓' : 'Rejected');
    refreshReviewSurfaces();
  }
}

// One record changed here (approved, rejected, deleted, notes reviewed): the
// cached list takes the change in place instead of fetching every record again.
// A fetch already in flight is discarded, as it predates the change.
function patchReview(next: Feature[]): void {
  allFeats = next;
  S.meta.counts = countsOf(allFeats);
  reviewGen++;
}

// Repaint whatever review surfaces are live after a mutation: always the map
// layer, plus the list + counts when the manage sheet is showing. Clears the
// tooltip/highlight so the just-moderated point doesn't keep a stale popup.
function refreshReviewSurfaces(): void {
  if (document.getElementById('points')) {
    updateReviewCounts(S.meta.counts);
    renderPoints();            // recomputes reviewFeats for the active filter + repaints the layer (also clears the selection)
  } else {
    reviewFeats = filterByStatus(allFeats, activeFilter());
    syncReviewLayer();
    clearSelection();
  }
}

// A marker/shape was tapped: highlight it, pop the tooltip, and highlight +
// scroll the matching list row (when the review list is showing).
function selectFromMap(idx: number): void {
  selectReviewFeature(idx);
  clearRowSelection();
  const row = document.querySelector<HTMLElement>(`.point-row[data-idx="${idx}"]`);
  if (row) { row.classList.add('point-row--sel'); row.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }
  const c = representativeCoord(reviewFeats[idx]?.geometry);
  if (c) {
    showRecordPopup(idx, c);
    S.map.easeTo({ center: c, offset: sheetLiftOffset(), duration: 300 });
  }
}

// Review: moderate the points. The records are fetched ONCE (ensureReviewData);
// the filter chips slice that cache in memory, so a chip tap is instant.
export function renderReviewTab(body: HTMLElement, revealRow?: string): void {
  const c = reviewLoaded ? countsOf(allFeats) : S.meta.counts;
  body.innerHTML = `
    <p class="hint" id="mcounts">${c.published} approved · ${c.pending} pending · ${c.rejected} rejected</p>
    ${c.pending ? `<div class="notice">
      <div><strong>${plural(c.pending, 'point')} awaiting your approval.</strong> People you share the map with can't see ${c.pending === 1 ? 'it' : 'them'}, and ${c.pending === 1 ? "it isn't" : "they aren't"} exported or published to bharatlas until you approve.</div>
      <button type="button" class="primary" id="approve-all">✓ Approve all ${c.pending}</button>
    </div>` : ''}
    <div class="row" id="pfilter" role="group" aria-label="Show points" style="margin:8px 0 4px">
      <button type="button" class="chip on" aria-pressed="true" data-s="">All ${c.total}</button>
      <button type="button" class="chip" aria-pressed="false" data-s="pending">Pending ${c.pending}</button>
      <button type="button" class="chip" aria-pressed="false" data-s="published">Approved ${c.published}</button>
      ${c.rejected ? `<button type="button" class="chip" aria-pressed="false" data-s="rejected">Rejected ${c.rejected}</button>` : ''}
    </div>
    <div id="points"><p class="hint">Loading points…</p></div>`;
  const approveAll = document.getElementById('approve-all') as HTMLButtonElement | null;
  if (approveAll) approveAll.onclick = () => busy(approveAll, () => approveAllShown());
  document.querySelectorAll<HTMLButtonElement>('#pfilter .chip').forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll('#pfilter .chip').forEach((x) => setPressed(x, x === b));
      reviewShown = 0; // a new filter starts at its first page
      renderPoints(); // in-memory filter — instant, no network
    };
  });
  if (reviewLoaded) {
    renderPoints(revealRow); // instant from the cache
    revalidateReview();  // quietly pull fresh data so submissions from elsewhere show up
  } else {
    void ensureReviewData().then(() => {
      const q = document.getElementById('points');
      if (!reviewLoaded) { if (q) q.innerHTML = '<p class="warn">Could not load points. Tap Review again to retry.</p>'; return; }
      updateReviewCounts(S.meta.counts);
      renderPoints();
    });
  }
}

// Approve all: only the pending points the owner was shown, each as shown (the
// server leaves any edited since, and counts them), sent in batches it takes.
async function approveAllShown(): Promise<void> {
  await ensureReviewData();
  if (!reviewLoaded) throw new Error('Could not load the points. Try again.');
  const total = { changed: 0, skipped: 0, stale: 0 };
  try {
    for (const seen of seenBatches(allFeats, 'pending', SEEN_BATCH)) {
      const r = await apiJson<{ changed: number; skipped?: number; stale?: number }>(`/collections/${S.ctx.id}/moderate-all`, S.ctx.token, { method: 'POST', body: JSON.stringify({ to: 'published', seen }) });
      total.changed += r.changed; total.skipped += r.skipped ?? 0; total.stale += r.stale ?? 0;
    }
  } finally {
    // Some batches may have gone through before a failure: show what is there now.
    invalidateReview();
    await ensureReviewData(true);
    renderManageTab(); // rebuild: notice clears, points show approved, counts refresh
  }
  const notes = [
    total.skipped ? `${total.skipped} still need their answers checked` : '',
    total.stale ? `${plural(total.stale, 'point')} changed since you opened the list, so ${total.stale === 1 ? 'it was' : 'they were'} not approved: check ${total.stale === 1 ? 'it' : 'them'} again` : '',
  ].filter(Boolean);
  toast(`Approved ${total.changed} ✓${notes.length ? ` ${notes.join('. ')}.` : ''}`);
}
const SEEN_BATCH = 500; // the most one moderate-all call takes (SEEN_MAX on the server)

// Stale-while-revalidate: the list is shown from cache instantly, then this quietly
// refetches (throttled) so points added or moderated elsewhere appear without a
// manual reload. It only re-renders when the record set actually changed, so it
// never yanks the list out from under the admin mid-scroll.
const REVALIDATE_MS = 30_000;
function revalidateReview(): void {
  if (Date.now() - lastReviewFetch < REVALIDATE_MS) return; // fetched recently: changes made here are already in the cache
  const before = reviewSignature(allFeats);
  void ensureReviewData(true).then(() => {
    if (reviewSignature(allFeats) !== before) { updateReviewCounts(S.meta.counts); renderPoints(); }
  });
}

// A one-line reminder that pending points are held back (invisible to shared
// links, excluded from exports) — shown atop Share + Data so the consequence sits
// where the owner acts. The Review tab carries the full notice + Approve-all.
export function pendingHint(): string {
  const c = reviewLoaded ? countsOf(allFeats) : S.meta.counts;
  if (!c.pending) return '';
  return `<div class="notice notice--inline"><div><strong>${plural(c.pending, 'point')} pending.</strong> Held back from people you share with, and from exports, until approved in Review.</div></div>`;
}

function activeFilter(): string {
  return (document.querySelector('#pfilter .chip.on') as HTMLElement | null)?.dataset.s || '';
}

// Fetch every record once (all statuses) into allFeats; the chips filter it in
// memory. Recomputes S.meta.counts locally so counts stay correct without a
// separate meta round-trip. Pass force to refresh the cache after a mutation.
async function ensureReviewData(force = false): Promise<void> {
  if (reviewLoaded && !force) return;
  const gen = reviewGen;
  try {
    const feats = await allRecords<Feature>();
    if (gen !== reviewGen) return; // invalidated mid-flight (e.g. a point was added) — discard this snapshot
    allFeats = feats;
    reviewLoaded = true;
    lastReviewFetch = Date.now();
    S.meta.counts = countsOf(allFeats);
  } catch { /* keep the previous cache */ }
}

// Update the counts line + filter-chip totals in place (no fetch).
function updateReviewCounts(c: Counts): void {
  const line = document.getElementById('mcounts');
  if (line) line.textContent = `${c.published} approved · ${c.pending} pending · ${c.rejected} rejected`;
  const label: Record<string, string> = { '': `All ${c.total}`, pending: `Pending ${c.pending}`, published: `Approved ${c.published}`, rejected: `Rejected ${c.rejected}` };
  document.querySelectorAll<HTMLElement>('#pfilter .chip').forEach((b) => {
    const t = label[b.dataset.s || ''];
    if (t) b.textContent = t;
  });
}

// After a mutation (moderate / delete / import): refresh the cache. The counts-line
// update is defensive — callers usually rebuild the whole panel right after.
export async function refreshCounts(): Promise<void> {
  await ensureReviewData(true);
  updateReviewCounts(S.meta.counts);
}

// Queue card label: the record's `name`, else the first author field value
// (the author may have renamed/removed the seeded `name` field).
function cardTitle(props: Record<string, unknown>): string {
  const named = props.name;
  if (typeof named === 'string' && named.trim()) return named;
  for (const [k, v] of Object.entries(props)) {
    if (!k.startsWith('_') && typeof v === 'string' && v.trim()) return v;
  }
  // A "just photos" point before it's checked: what the model says the photo shows.
  const said = (props._ai as { description?: string } | null | undefined)?.description;
  return said ? said : (props._photos as unknown[] | undefined)?.length ? 'Photo' : '(no name)';
}

// The admin point manager: every marked point (filtered) with per-point CRUD —
// approve/reject (moderation), edit (opens the record editor with the admin
// token), delete. Read = list; Update = edit link; Delete = delete; Create =
// the "+ Add points" button (capture) or a contributor's own add.
// Compact, tappable list — scales to hundreds of points. Titles wrap (never
// truncate). Per-point actions live in the review detail, not the row.
// Render the current filter's rows from the in-memory cache (no network). The
// records are loaded once by ensureReviewData; chip taps just re-run this.
// A page of rows at a time: a map can hold 100k points, and one innerHTML of
// them all froze phones. revealRow (Back from a point) shows enough to include it.
let reviewShown = 0;
function renderPoints(revealRow?: string): void {
  const q = document.getElementById('points');
  if (!q) return;
  const status = activeFilter();
  reviewFeats = filterByStatus(allFeats, status);
  const at = revealRow ? reviewFeats.findIndex((f) => String(f.id) === revealRow) : -1;
  reviewShown = rowsToShow(reviewShown, reviewFeats.length, at);
  clearSelection();     // the previous selection points at stale indices
  syncReviewLayer();    // redraw the clickable markers for this filter
  fitToFeatures(reviewFeats);
  if (!reviewFeats.length) {
    q.innerHTML = (status && allFeats.length)
      ? `<p class="empty">No ${status === 'published' ? 'approved' : status} points.</p>`
      : '<p class="empty">No points here yet. Share the collect link and they will show up as people add them.</p>';
    return;
  }
  q.innerHTML = pointRowsHtml(0, reviewShown) + showMoreHtml();
  wirePointRows(q);
}

function pointRowsHtml(from: number, to: number): string {
  return reviewFeats.slice(from, to).map((f, k) => {
    const st = statusOf(f);
    const geom = f.geometry?.type && f.geometry.type !== 'Point' ? `${nounFor(f.geometry.type)} · ` : '';
    return `<button type="button" class="point-row" data-idx="${from + k}" data-id="${escapeHtml(String(f.id))}">
      <span class="point-row__title">${escapeHtml(geom)}${escapeHtml(cardTitle(f.properties))}</span>
      <span class="badge badge--${st}">${st}</span>
      <span class="point-row__chev" aria-hidden="true">›</span>
    </button>`;
  }).join('');
}

function showMoreHtml(): string {
  const left = reviewFeats.length - reviewShown;
  return left > 0 ? `<button type="button" class="wide" id="points-more">Show more (${left.toLocaleString('en-IN')} left)</button>` : '';
}

// Rows are wired once each; "Show more" appends the next page in place and
// moves focus to its first row (the button it was on goes away).
function wirePointRows(q: HTMLElement): void {
  q.querySelectorAll<HTMLButtonElement>('.point-row:not([data-wired])').forEach((b) => {
    b.dataset.wired = '';
    b.onclick = () => openReview(Number(b.dataset.idx));
  });
  const more = q.querySelector<HTMLButtonElement>('#points-more');
  if (more) more.onclick = () => {
    const from = reviewShown;
    reviewShown = rowsToShow(reviewShown + 1, reviewFeats.length, from);
    more.insertAdjacentHTML('beforebegin', pointRowsHtml(from, reviewShown));
    more.outerHTML = showMoreHtml();
    wirePointRows(q);
    q.querySelector<HTMLElement>(`.point-row[data-idx="${from}"]`)?.focus();
  };
}

const photoCount = (v: unknown): string => {
  const n = Array.isArray(v) ? v.length : 0;
  return n ? `${plural(n, 'photo')}` : 'No photos';
};
const fmtVal = (v: unknown): string => (Array.isArray(v) ? v.join(', ') : v == null || v === '' ? 'n/a' : String(v));

// One attribute row per (non-deleted) field — shared by the review sheet
// (prefix "attr") and the map tooltip (prefix "pop-attr"). Empty-state per caller.
function attrRowsHtml(p: Record<string, unknown>, prefix: string): string {
  return visibleFields(S.meta.schema.fields)
    .map((fl) => `<div class="${prefix}"><span class="${prefix}__k">${escapeHtml(fl.label)}</span><span class="${prefix}__v">${escapeHtml(fl.type === 'photo' ? photoCount(p[fl.key]) : fmtVal(p[fl.key]))}</span></div>`)
    .join('');
}

// Lift a point into the band above the review sheet (which floats over the map).
function sheetLiftOffset(): [number, number] { return [0, -Math.round(window.innerHeight * 0.2)]; }

function clearRowSelection(): void {
  document.querySelectorAll('.point-row--sel').forEach((el) => el.classList.remove('point-row--sel'));
}

export function clearHighlight(): void {
  if (reviewMarker) { reviewMarker.remove(); reviewMarker = undefined; }
  recordPopup?.remove(); recordPopup = undefined;
  selectReviewFeature(null);
}

// Tap a point → see it on the map (fly + highlight) + every attribute, and
// verify: approve / reject / edit / delete right there.
function openReview(idx: number): void {
  const f = reviewFeats[idx];
  if (!f) return;
  const p = f.properties as {
    _status?: string; _contributor?: string; _admin_ctx?: { state?: string; district?: string } | null; _source?: string; _link_label?: string | null; _captured_at?: string | null; _created_at?: string;
    _photos?: Array<{ field: string; id: string; url: string }>; _ai?: Notes | null; [k: string]: unknown;
  };
  const st = p._status || 'published';

  const c = representativeCoord(f.geometry);
  clearHighlight();
  releasePhotos(); // the previous point's photos are no longer shown
  selectReviewFeature(idx); // emphasise the same feature on the map
  if (c) {
    reviewMarker = new maplibregl.Marker({ color: '#d97706' }).setLngLat(c).addTo(S.map);
    S.map.easeTo({ center: c, zoom: Math.max(S.map.getZoom(), 14), offset: sheetLiftOffset(), duration: 500 });
  }

  const attrs = attrRowsHtml(p, 'attr');
  // meta line: who (source or a named contributor; nothing for an unnamed capture) + place
  const meta = [recordWho(p._source, p._contributor), recordVia(p._link_label), recordWhen(p._captured_at, p._created_at), recordPlace(p._admin_ctx)]
    .filter(Boolean).map(escapeHtml).join(' · ');
  const panel = document.getElementById('panel')!;
  panel.innerHTML = sheetHtml(`
      <div class="row" style="justify-content:space-between;align-items:flex-start;gap:8px">
        <strong ${SHEET_TITLE} style="flex:1">${escapeHtml(cardTitle(p))}</strong>
        <span class="badge badge--${st}">${st}</span>
      </div>
      ${meta ? `<p class="hint">${meta}</p>` : ''}
      ${p._photos?.length ? '<div class="review-photos" id="rv-photos"></div>' : ''}
      <div class="attrs">${attrs || '<p class="hint">No fields on this map.</p>'}</div>
      ${aiNotesHtml(p._ai ?? null, mapFields(), p, modeOf(mapSchema()), st)}`, { foot: `
      ${st === 'pending'
        ? `<div class="row" style="margin-bottom:8px"><button class="danger" id="rv-reject" style="flex:1">✗ Reject</button><button class="primary" id="rv-approve" style="flex:1">✓ Approve</button></div>`
        : st === 'rejected'
          ? `<button class="primary" id="rv-approve" style="width:100%;margin-bottom:8px">✓ Approve</button>`
          : ''}
      <div class="row">
        <button id="rv-back" style="flex:1">← List</button>
        <button id="rv-edit" style="flex:1">✎ Edit</button>
        <button class="danger" id="rv-delete" style="flex:1">🗑 Delete</button>
      </div>` });

  focusSheet(panel);
  // Back to the list, focus on this point's row (the title, if it has gone).
  const back = () => { clearHighlight(); void manageSheet({ row: String(f.id) }); };
  (document.getElementById('rv-back') as HTMLButtonElement).onclick = back;
  if (p._photos?.length) showReviewPhotos(document.getElementById('rv-photos')!, p._photos.map((x) => x.url));
  // A point filled in from its photo is approved with its notes ("Looks right, approve").
  if (document.getElementById('ai-approve')) document.getElementById('rv-approve')?.remove();
  wireAiReview(String(f.id), back);
  (document.getElementById('rv-edit') as HTMLButtonElement).onclick = () => { location.href = recordUrl('', S.ctx.id, String(f.id), S.ctx.token); };
  const moderate = async (s: string) => {
    if (await moderateShown(String(f.id), s, () => reopen(String(f.id), back))) back();
  };
  // Each button is disabled while its request runs, so a double tap sends once.
  for (const [id, status] of [['rv-approve', 'published'], ['rv-reject', 'rejected']] as const) {
    const b = document.getElementById(id) as HTMLButtonElement | null;
    if (b) b.onclick = () => void busy(b, () => moderate(status), true);
  }
  const del = document.getElementById('rv-delete') as HTMLButtonElement;
  confirmTwice(del, 'Tap to confirm', (rearm) => busy(del, async () => {
    try { await apiJson(`/records/${f.id}`, S.ctx.token, { method: 'DELETE' }); } catch (e) { rearm(); throw e; } // busy says why
    patchReview(withoutRecord(allFeats, String(f.id)));
    back();
  }));
}

// The point's photos in review: the first one large, the rest as thumbnails;
// any of them full screen on tap. Pending photos are private, so fetched with the token.
function showReviewPhotos(box: HTMLElement, urls: string[]): void {
  void Promise.all(urls.map((u) => authedSrc(u, S.ctx.token))).then((srcs) => {
    const ok = srcs.filter(Boolean);
    if (!ok.length) { box.innerHTML = '<p class="hint">Photos could not be loaded.</p>'; return; }
    box.innerHTML = ok.map((src, i) => `<button type="button" class="${i === 0 ? 'review-photo--main' : 'review-photo'}" data-i="${i}" aria-label="Photo ${i + 1} of ${ok.length}, open full screen"><img src="${escapeHtml(src)}" alt=""></button>`).join('');
    box.querySelectorAll<HTMLButtonElement>('button[data-i]').forEach((b) => { b.onclick = () => openViewer(ok, Number(b.dataset.i)); });
  });
  box.innerHTML = '<span class="spinner"></span>';
}

// Accept, discard, or (a "just photos" point) accept and approve, then go on
// to the next point waiting for a check.
function wireAiReview(id: string, back: () => void): void {
  const send = async (body: Record<string, unknown>): Promise<boolean> => {
    const desc = document.getElementById('ai-desc') as HTMLTextAreaElement | null;
    if (desc && body.action === 'accept') body.description = desc.value;
    // Accepting fills the point's blanks: only over the version shown.
    if (body.action === 'accept') body.rev = revOf(allFeats.find((x) => String(x.id) === id) ?? { properties: {} });
    try {
      const reply = await apiJson<{ review: string; status?: string; rev?: number; properties?: Record<string, unknown> }>(`/records/${id}/ai`, S.ctx.token, { method: 'POST', body: JSON.stringify(body) });
      patchReview(withAiReview(allFeats, id, reply, body.description as string | undefined));
      return true;
    } catch (e) {
      if (tookNewerVersion(e)) reopen(id, back);
      else toast((e as Error).message, 'error');
      return false;
    }
  };
  document.getElementById('ai-discard')?.addEventListener('click', async () => { if (await send({ action: 'discard' })) { toast('Notes discarded'); reopen(id, back); } });
  document.getElementById('ai-accept')?.addEventListener('click', async () => { if (await send({ action: 'accept' })) { toast('Notes accepted ✓'); reopen(id, back); } });
  document.getElementById('ai-approve')?.addEventListener('click', async () => {
    if (!(await send({ action: 'accept', approve: true }))) return;
    toast('Approved ✓');
    const next = allFeats.findIndex((x) => String(x.id) !== id && statusOf(x) === 'pending');
    if (next < 0) { back(); return; }
    reviewFeats = allFeats;
    syncReviewLayer();
    openReview(next);
  });
}

// The same point again, from the refreshed records (its notes have changed).
function reopen(id: string, back: () => void): void {
  reviewFeats = allFeats;
  syncReviewLayer();
  const i = allFeats.findIndex((x) => String(x.id) === id);
  if (i >= 0) openReview(i); else back();
}

const mapSchema = (): Meta['schema'] => S.meta.schema;
const mapFields = (): Field[] => S.meta.schema.fields;
