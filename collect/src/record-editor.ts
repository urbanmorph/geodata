// A contributor's own record (/c/<id>/r/<record-id>#<rec_>): edit, delete or
// remove their name, with the record token.
import { buildBaseStyle, getStoredBasemap, normalizeBasemap, INDIA_CENTER } from './basemap';
import { apiJson } from './api';
import { validateRecordProperties } from './schema/validate-record';
import { representativeCoord } from './geo/admin-ctx';
import { escapeHtml } from './util';
import { toast } from './toast';
import { confirmTwice, busy } from './buttons';
import { wireLocate } from './geo/locate-button';
import { fieldsHtml, wireChips, fillAnswers, readAnswers } from './form-fields';
import { rememberRecord, forgetRecord, recordLabel, myMaps, backLink } from './maps-store';
import { modeOf } from './schema/modes';
import { uploadPhoto } from './send-queue';
import { scopeOfToken } from '../../shared/token-scope.mjs';
import { ACCENT, type Meta, S, app, cap, nounFor } from './app-state';
import { addShapeLayers, crosshairLngLat, crosshairScreenOffset, easeToFix, marker, mountMap } from './map-view';
import { installSheetMetrics, mountPhotoFields, sheetHtml } from './sheet';
import { visibleFields } from './schema/hidden';

// The contributor's own record: edit / delete / de-identify via the rec_ token
// (reached at /c/<id>/r/<record-id>#<rec_>).
export async function recordEditor(): Promise<void> {
  const rec = await apiJson<{
    id: string; status: string; contributor: string | null;
    geometry: { type: string; coordinates: number[] };
    properties: Record<string, unknown>;
    photos?: Array<{ field: string; id: string; url: string }>;
    schema: Meta['schema']; collection_name: string;
  }>(`/records/${S.ctx.recordId}`, S.ctx.token);
  const fields = visibleFields(rec.schema.fields);
  const isPoint = rec.geometry.type === 'Point';
  const noun = nounFor(rec.geometry.type);
  const center = representativeCoord(rec.geometry) ?? INDIA_CENTER;
  // Opened from an emailed/copied edit link: save it to "Your maps" too.
  rememberRecord(S.ctx.id, rec.collection_name, { id: rec.id, label: recordLabel(rec.properties, noun), link: location.href });

  app.innerHTML = `
    <div class="topbar"><a href="${escapeHtml(backLink(myMaps(), S.ctx.id))}" aria-label="Back">←</a><span>Your ${noun}</span>
      <span class="muted" style="margin-left:auto">${escapeHtml(rec.collection_name)}</span></div>
    <div class="map">
      <div id="map"></div>${isPoint ? '<div class="crosshair" aria-hidden="true"></div>' : ''}
      <div class="map-loading" id="maploading"><span class="spinner"></span> Loading map…</div>
      ${isPoint ? '<button class="locate" id="locate" aria-label="Use my location">◎</button>' : ''}
    </div>
    <div id="panel">${sheetHtml(`
        <strong>Edit your ${noun}</strong>
        <p class="hint">${isPoint ? 'Move the map to reposition; update the details.' : 'Update the details below.'} Status: ${escapeHtml(rec.status)}.</p>
        ${fieldsHtml(fields)}`, { form: 'recform', foot: `
        <button class="primary" id="save">Save changes</button>
        <div class="row" style="margin-top:8px">
          <button type="button" id="deid" style="flex:1"${rec.contributor ? '' : ' disabled'}>Remove my name</button>
          <button type="button" id="del" style="flex:1">Delete ${noun}</button>
        </div>` })}</div>`;
  installSheetMetrics();

  S.map = mountMap(buildBaseStyle(getStoredBasemap() ?? normalizeBasemap(rec.schema.basemap)), center, isPoint ? 16 : 14);
  // Only rewrite the point's location if the user actually repositioned it — a
  // plain "fix a typo and Save" must leave the point exactly where it was.
  let moved = false;
  S.map.on('dragstart', () => { moved = true; });
  S.map.on('load', () => {
    if (isPoint) {
      marker(center);
      // Sit the point UNDER the crosshair (which rides above map centre), so the
      // marker and the target line up and repositioning reads true.
      S.map.easeTo({ center, offset: crosshairScreenOffset(), duration: 0 });
      return;
    }
    S.map.addSource('rec', { type: 'geojson', data: { type: 'Feature', geometry: rec.geometry as GeoJSON.Geometry, properties: {} } });
    addShapeLayers('rec', { 'fill-color': ACCENT, 'fill-opacity': 0.15 }, { 'line-color': ACCENT, 'line-width': 2.5 });
  });

  const panel = document.getElementById('panel')!;
  // Photos: shown with this link's token; only the map's admin can add new ones here.
  const isAdmin = scopeOfToken(S.ctx.token) === 'admin';
  const photoInputs = mountPhotoFields(panel, fields, !!rec.schema.data_saver, (f) => ({
    token: S.ctx.token, canAdd: isAdmin, initial: (rec.photos ?? []).filter((x) => x.field === f.key),
  }));
  wireChips(panel);
  fillAnswers(panel, fields, rec.properties);

  const locateBtn = document.getElementById('locate') as HTMLButtonElement | null;
  if (locateBtn) wireLocate(locateBtn, (lngLat) => { moved = true; easeToFix(lngLat); });

  (document.getElementById('save') as HTMLButtonElement).onclick = async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const form = document.getElementById('recform') as HTMLFormElement;
    if (!form.reportValidity()) return;
    if (photoInputs.some((p) => p.busy())) { toast('One moment: a photo is still being made ready'); return; }
    await busy(btn, async () => {
      const raw = readAnswers(panel, fields);
      for (const p of photoInputs) {
        const ids: string[] = [];
        for (const it of p.items()) {
          if (it.id) { ids.push(it.id); continue; }
          const up = await uploadPhoto(S.ctx.id, S.ctx.token, { client_id: it.client_id, bytes: it.bytes!, meta: it.meta });
          if (!up.ok) throw new Error(`Couldn't upload a photo: ${up.error}`);
          ids.push(up.id);
        }
        if (ids.length) raw[p.field.key] = ids;
      }
      const valid = validateRecordProperties(fields, raw, { photosOnly: !isAdmin && modeOf(rec.schema) === 'photos_ai' });
      if (!valid.ok) { toast(valid.error, 'error'); return; }
      // Points can be repositioned by panning; shapes edit properties only. Only
      // write geometry when the user actually moved the map (else leave it put).
      const body: Record<string, unknown> = { properties: valid.properties };
      if (isPoint && moved) body.geometry = { type: 'Point', coordinates: crosshairLngLat() };
      await apiJson(`/records/${S.ctx.recordId}`, S.ctx.token, { method: 'PATCH', body: JSON.stringify(body) });
      toast('Saved ✓');
    }, true);
  };

  const deid = document.getElementById('deid') as HTMLButtonElement;
  deid.onclick = () => busy(deid, async () => {
    await apiJson(`/records/${S.ctx.recordId}/deidentify`, S.ctx.token, { method: 'POST' });
    toast('Your name was removed ✓');
  });

  const del = document.getElementById('del') as HTMLButtonElement;
  confirmTwice(del, 'Tap again to delete', () => busy(del, async () => {
    await apiJson(`/records/${S.ctx.recordId}`, S.ctx.token, { method: 'DELETE' });
    forgetRecord(S.ctx.id, S.ctx.recordId!);
    app.innerHTML = `<div class="pad"><h1>${cap(noun)} deleted</h1><p class="hint">Your contribution was removed.</p><a class="btn" href="${escapeHtml(backLink(myMaps(), S.ctx.id))}">← Back to the map</a></div>`;
  }));
}
