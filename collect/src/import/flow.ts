// The owner's import: read a file, match its columns to the form, check, and
// send it in chunks, then report every row.
import { apiJson } from '../api';
import type { ImportReply } from './report';
import { escapeHtml, downloadText, plural } from '../util';
import { requiredMark } from '../form-fields';
import { toast } from '../toast';
import type { Parsed } from './parse';
import type { Mapping } from './build';
import { refreshCounts } from '../admin/review';
import { S } from '../app-state';
import { visibleFields } from '../schema/hidden';

// Import (Phase 5): parse a file → map columns to fields → validate → bulk POST.
export async function importFlow(file: File): Promise<void> {
  const panel = document.getElementById('import-panel');
  if (!panel) return;
  // Admin-only import code, loaded on demand.
  const [{ detectFormat, parseImport }, { autoMapping, buildRecords, errorsToCSV }, { importReport, importReportHtml, importInChunks }, { summarizeErrors }] =
    await Promise.all([import('./parse'), import('./build'), import('./report'), import('./check')]);
  const format = detectFormat(file.name);
  if (!format) { panel.innerHTML = '<p class="warn">Use a .csv, .geojson or .kml file.</p>'; return; }
  let parsed: Parsed;
  try { parsed = parseImport(await file.text(), format); }
  catch (e) { panel.innerHTML = `<p class="warn">Couldn't read the file: ${escapeHtml((e as Error).message)}</p>`; return; }
  if (!parsed.features.length) { panel.innerHTML = '<p class="hint">No rows found in the file.</p>'; return; }

  const fields = visibleFields(S.meta.schema.fields);
  const needsLngLat = format === 'csv';
  const guess = autoMapping(fields, parsed.columns);
  const opts = (sel?: string): string =>
    `<option value="">choose a column</option>` + parsed.columns.map((c) => `<option${c === sel ? ' selected' : ''}>${escapeHtml(c)}</option>`).join('');
  const n = parsed.features.length;
  // A column map (applies to ALL rows), not a single-record form.
  panel.innerHTML = `
    <p class="hint"><strong>${plural(n, 'row')}</strong> found in your ${format.toUpperCase()} file. Match each map field to a column from the file. This applies to <strong>all ${n}</strong> at once, not one point.</p>
    ${needsLngLat
      ? `<div class="maplabel">Location <span class="hint">(a CSV keeps coordinates in columns)</span></div>
         <div class="maprow"><span>Longitude</span><select data-map="lng" aria-label="Longitude column">${opts(guess.lng)}</select></div>
         <div class="maprow"><span>Latitude</span><select data-map="lat" aria-label="Latitude column">${opts(guess.lat)}</select></div>`
      : `<p class="hint">Locations come from the file's own geometry, so there's nothing to match for coordinates.</p>`}
    <div class="maplabel">Fields <span class="hint">(which column fills each)</span></div>
    ${fields.map((f) => `<div class="maprow"><span>${escapeHtml(f.label)}${f.required ? ` ${requiredMark()}` : ''}</span><select data-field="${f.key}" aria-label="Column for ${escapeHtml(f.label)}">${opts(guess.fields[f.key])}</select></div>`).join('')}
    <div id="map-preview" class="hint" style="margin:10px 0"></div>
    <div class="maplabel">Where's this data from? ${requiredMark()} <span class="hint">(the source, shown in the published credit)</span></div>
    <input id="imp-source" placeholder="e.g. SOI Forest Atlas 2021, or a link" maxlength="200" aria-label="Where's this data from?" required />
    <label class="chip" style="gap:8px;margin-top:10px;align-items:flex-start;border-radius:var(--radius-xl);padding:10px 12px"><input type="checkbox" id="imp-rights" required style="width:auto;min-height:auto;margin-top:3px"><span style="white-space:normal;font-weight:400;font-size:var(--fs-sm)">I have the right to publish this under the map's licence (${escapeHtml(S.meta.license)}): it's my own data, or from a source whose terms allow it. ${requiredMark()}</span></label>
    <button class="primary" id="do-import" style="margin-top:12px">Import all ${n} rows</button>
    <div id="import-result"></div>`;

  const readMapping = (): Mapping => {
    const m: Mapping = { fields: {} };
    if (needsLngLat) {
      m.lng = (panel.querySelector('[data-map="lng"]') as HTMLSelectElement).value || undefined;
      m.lat = (panel.querySelector('[data-map="lat"]') as HTMLSelectElement).value || undefined;
    }
    panel.querySelectorAll<HTMLSelectElement>('[data-field]').forEach((s) => { if (s.value) m.fields[s.dataset.field!] = s.value; });
    return m;
  };
  // Live preview of the first row so the mapping is tangible (bulk, not entry).
  const preview = (): void => {
    const el = document.getElementById('map-preview');
    if (!el) return;
    const { records, errors } = buildRecords(parsed.features.slice(0, 1), readMapping(), fields, S.meta.schema.geometry);
    if (records.length) {
      const g = records[0].geometry as { type: string; coordinates: number[] };
      const props = records[0].properties as Record<string, unknown>;
      const label = String(props.name ?? Object.values(props)[0] ?? '(unnamed)');
      const where = g.type === 'Point' ? `${g.coordinates[0]}, ${g.coordinates[1]}` : g.type.toLowerCase();
      el.innerHTML = `Preview · row 1 → <strong>${escapeHtml(label)}</strong> at ${escapeHtml(where)}`;
    } else {
      el.innerHTML = `<span class="warn">Row 1 won't import: ${escapeHtml(errors[0]?.error || 'check the mapping')}</span>`;
    }
  };
  panel.querySelectorAll('select').forEach((s) => { (s as HTMLSelectElement).onchange = preview; });
  preview();

  (document.getElementById('do-import') as HTMLButtonElement).onclick = async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const source = (document.getElementById('imp-source') as HTMLInputElement).value.trim();
    const rights = (document.getElementById('imp-rights') as HTMLInputElement).checked;
    if (!rights) { toast('Tick the box: you can publish this under the map licence', 'error'); return; }
    if (!source) { toast('Name where this data comes from', 'error'); return; }
    const plan = buildRecords(parsed.features, readMapping(), fields, S.meta.schema.geometry);
    const result = document.getElementById('import-result')!;
    btn.disabled = true;
    // Every row is accounted for: added, skipped here, or refused by the server.
    const reply = await importInChunks(plan.records, (records) => apiJson<ImportReply>(`/collections/${S.ctx.id}/import`, S.ctx.token, {
      method: 'POST',
      body: JSON.stringify({ records, source, rights_confirmed: true, client_skipped: { count: plan.errors.length, reasons: summarizeErrors(plan.errors) } }),
    }));
    if ('failed' in reply) btn.disabled = false;
    const report = importReport(parsed.features, plan, reply);
    if (report.added) await refreshCounts(); // refetch the cache so Review shows the imported points
    result.innerHTML = importReportHtml(report);
    const dl = document.getElementById('dl-not-added') as HTMLButtonElement | null;
    if (dl) dl.onclick = () => downloadText(errorsToCSV(report.notAdded), 'rows-not-added.csv', 'text/csv');
  };
}
