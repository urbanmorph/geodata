// The owner's Manage sheet: its Review / Share / Data tabs, downloads, and
// submitting the map to bharatlas.
import { apiJson } from '../api';
import { focusSheet, SHEET_TITLE } from '../sheet-focus';
import { escapeHtml, downloadText, plural } from '../util';
import { toast } from '../toast';
import { busy } from '../buttons';
import { setPressed } from '../form-fields';
import type { ExportFeature } from '../export/formats';
import { releasePhotos } from '../photos/widget';
import { mimeFor } from '../../../shared/mime.mjs';
import { savedLine, pendingLine } from '../publish/confirm';
import { clearHighlight, clearSelection, pendingHint, renderReviewTab } from './review';
import { editFormSheet, editSettings } from './settings';
import { renderShareTab } from './share-tab';
import { S, allRecords } from '../app-state';
import { captureSheet, leaveCapture } from '../capture/capture-ui';
import { importFlow } from '../import/flow';
import { safetyFooter, sheetHtml } from '../sheet';

// The admin sheet is tabbed so each job stands alone (the old one-scroll panel
// stacked review + share + download + import together). Review is the daily job
// and stays the default; Share and Data sit one tap away. Publish + Add points
// stay in the footer, reachable from any tab.
type ManageTab = 'review' | 'share' | 'data';
let manageTab: ManageTab = 'review';

/** focus: false on page load (focus stays put), else what to focus once drawn:
 *  the title, a control (Back from a sheet opened here), or a point's row. */
export async function manageSheet(focus: false | string | { row: string } = ''): Promise<void> {
  clearHighlight(); // leaving a review detail clears the map highlight
  releasePhotos(); // ...and lets go of its private photos
  leaveCapture(); // mid-walk or mid-corner: stop the GPS and let the screen sleep
  // meta was loaded at boot; counts are kept fresh from the record cache, so no
  // per-open refetch (this ran on every tab-in and every back-out of a review).
  const c = S.meta.counts;
  const panel = document.getElementById('panel')!;
  panel.innerHTML = sheetHtml(`
      <div class="row" style="justify-content:space-between;align-items:center">
        <strong ${SHEET_TITLE}>Manage map</strong>
        <span class="row" style="gap:6px">
          <button id="edit-form" class="btn-sm">✎ Form</button>
          <button id="edit-settings" class="btn-sm">✎ Settings</button>
        </span>
      </div>
      <div class="tabs" id="mtabs" role="group" aria-label="Manage sections">
        <button type="button" data-t="review">Review${c.pending ? ` · ${c.pending}` : ''}</button>
        <button type="button" data-t="share">Share</button>
        <button type="button" data-t="data">Data</button>
      </div>
      <div id="tabbody"></div>`,
  { back: ['back', '+ Add points'], primary: ['publish', 'Submit to bharatlas'] });
  (document.getElementById('back') as HTMLButtonElement).onclick = captureSheet;
  (document.getElementById('publish') as HTMLButtonElement).onclick = confirmPublish;
  (document.getElementById('edit-settings') as HTMLButtonElement).onclick = () => void editSettings();
  (document.getElementById('edit-form') as HTMLButtonElement).onclick = () => void editFormSheet();
  document.querySelectorAll<HTMLButtonElement>('#mtabs button').forEach((b) => {
    b.onclick = () => { manageTab = b.dataset.t as ManageTab; renderManageTab(); };
  });
  const row = typeof focus === 'object' ? focus.row : undefined;
  renderManageTab(row);
  if (focus !== false) focusSheet(panel, row ? `.point-row[data-id="${CSS.escape(row)}"]` : typeof focus === 'string' && focus ? focus : undefined);
}

export function renderManageTab(revealRow?: string): void {
  document.querySelectorAll<HTMLElement>('#mtabs button').forEach((b) => setPressed(b, b.dataset.t === manageTab));
  const body = document.getElementById('tabbody');
  if (!body) return;
  if (manageTab !== 'review') clearSelection(); // don't leave a tooltip/highlight behind
  if (manageTab === 'share') return renderShareTab(body);
  if (manageTab === 'data') return renderDataTab(body);
  return renderReviewTab(body, revealRow);
}

// Data: download every point, or bulk-import a file.
function renderDataTab(body: HTMLElement): void {
  body.innerHTML = `
    ${pendingHint()}
    <strong style="display:block">Download the data</strong>
    <p class="hint">Every approved point, to use anywhere.</p>
    <div class="row">
      <button data-dl="geojson">GeoJSON</button>
      <button data-dl="csv">CSV</button>
      <button data-dl="kml">KML</button>
    </div>
    <strong style="display:block;margin-top:14px">Import data</strong>
    <p class="hint">Add many points at once from a CSV, GeoJSON or KML file.</p>
    <label class="btn wide" style="cursor:pointer">⬆ Choose a file<input id="import-file" type="file" accept=".csv,.geojson,.json,.kml" hidden></label>
    <div id="import-panel"></div>
    ${safetyFooter()}`;
  body.querySelectorAll<HTMLButtonElement>('button[data-dl]').forEach((b) => {
    b.onclick = () => void downloadData(b.dataset.dl as 'geojson' | 'csv' | 'kml');
  });
  (document.getElementById('import-file') as HTMLInputElement).onchange = (e) => {
    const file = (e.target as HTMLInputElement).files?.[0];
    if (file) void importFlow(file);
  };
}

const slug = (s: string): string => (s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'collect-map';

// Fetch every record and hand the author a file — no server round-trip.
async function downloadData(format: 'geojson' | 'csv' | 'kml'): Promise<void> {
  try {
    const { toGeoJSON, toCSV, toKML } = await import('../export/formats'); // admin-only, loaded on demand
    const features = await allRecords<ExportFeature>();
    if (!features.length) { toast('No points to download yet'); return; }
    // The owner's download keeps hidden fields too: hiding keeps the data.
    const keys = S.meta.schema.fields.map((f) => f.key);
    const [content, ext] =
      format === 'geojson' ? [toGeoJSON(features, keys), 'geojson']
      : format === 'csv' ? [toCSV(features, keys), 'csv']
      : [toKML(features, keys, S.meta.name), 'kml'];
    downloadText(content, `${slug(S.meta.name)}.${ext}`, mimeFor(ext));
    toast(`Downloaded ${plural(features.length, 'point')} as ${ext.toUpperCase()}`);
  } catch (e) {
    toast((e as Error).message, 'error');
  }
}

// Publishing to the public catalog is a bigger step than "save" — the points are
// already on this map. Explain that first; it curbs accidental catalog submissions
// from people who think publishing is how they view or keep their data.
function confirmPublish(): void {
  const c = S.meta.counts;
  const panel = document.getElementById('panel')!;
  panel.innerHTML = sheetHtml(`
    <strong>Submit to bharatlas?</strong>
    <p class="hint">${savedLine(c.published)} Submitting sends them to <strong>bharatlas</strong> as an open layer. <strong>A bharatlas maintainer reviews and approves every submission before it goes live</strong> at bharatlas.com, so it won't be public until then. Do this once the map is ready to share widely.</p>
    ${c.pending ? `<p class="hint">${pendingLine(c.pending)}</p>` : ''}`,
  { back: 'pub-cancel', primary: ['pub-go', c.published ? `Submit ${c.published} for review` : 'Submit'] });
  (document.getElementById('pub-cancel') as HTMLButtonElement).onclick = () => void manageSheet();
  (document.getElementById('pub-go') as HTMLButtonElement).onclick = (e) => void runPublish(e.currentTarget as HTMLButtonElement);
}

// A big map is read and written in pages on the server: give it time. A retry
// after a lost reply returns the same submission (nothing new since).
const PUBLISH_WAIT_MS = 120_000;

async function runPublish(btn: HTMLButtonElement): Promise<void> {
  await busy(btn, async () => {
    const res = await apiJson<{ version: number; feature_count: number; message?: string; unchanged?: boolean }>(
      `/collections/${S.ctx.id}/publish`, S.ctx.token, { method: 'POST' }, PUBLISH_WAIT_MS,
    );
    // unchanged: nothing new since that version (often a retry whose first reply was lost).
    toast(res.unchanged ? `Nothing new since v${res.version}` : `Submitted v${res.version} · ${res.feature_count} features`);
    const panel = document.getElementById('panel')!;
    panel.innerHTML = sheetHtml(`
      <strong>${res.unchanged ? 'Already submitted' : 'Submitted for review ✓'}</strong>
      <p class="hint">Version ${res.version} · ${res.feature_count} features. ${escapeHtml(res.message || 'A curator reviews it before it goes live on bharatlas.')}</p>`,
    { foot: '<button id="back">← Back to manage</button>' });
    (document.getElementById('back') as HTMLButtonElement).onclick = () => void manageSheet();
  });
}
