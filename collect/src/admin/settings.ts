// The owner's "Edit map settings" and "Edit form" sheets.
import { type RefLayer } from '../geo/catalog';
import { mountLayerPicker } from '../geo/layer-picker';
import { CATEGORIES, OPEN_LICENCES } from '../options';
import { apiJson, loadErrorText, ApiError } from '../api';
import type { BuilderField } from '../schema-builder';
import { focusSheet, SHEET_TITLE } from '../sheet-focus';
import { escapeHtml, plural } from '../util';
import { requiredMark } from '../form-fields';
import { toast } from '../toast';
import { busy } from '../buttons';
import { rememberMap } from '../maps-store';
import { modeOf } from '../schema/modes';
import { readDataYear } from '../schema/data-year';
import { modeChoices } from '../create/plan';
import { manageSheet } from './manage';
import { type Meta, S, allRecords } from '../app-state';
import { sheetHtml } from '../sheet';

// Admin "Edit map settings" — fix the name/description/purpose/category/data
// year + map background/reference layer. Licence editable only with no records.
export async function editSettings(): Promise<void> {
  const panel = document.getElementById('panel')!;
  const s = S.meta.schema;
  const locked = S.meta.counts.total > 0;
  const sel = (v: string, cur: string): string => (v === cur ? ' selected' : '');
  panel.innerHTML = sheetHtml(`
      <strong ${SHEET_TITLE}>Edit map settings</strong>
      <label for="e-name">Name ${requiredMark()}</label><input id="e-name" maxlength="120" value="${escapeHtml(S.meta.name)}" required />
      <label for="e-purpose">What's it for? ${requiredMark()}</label><textarea id="e-purpose" maxlength="2000" required>${escapeHtml(S.meta.purpose)}</textarea>
      <label for="e-desc">Description <span class="hint">(optional)</span></label><input id="e-desc" maxlength="2000" value="${escapeHtml(S.meta.description || '')}" />
      <label for="e-category">Theme</label><select id="e-category">${CATEGORIES.map(([id, l]) => `<option value="${id}"${sel(id, s.category || 'other')}>${l}</option>`).join('')}</select>
      <label for="e-mode">How people collect</label>
      <select id="e-mode">${modeChoices(s.geometry).map((m) => `<option value="${m.id}"${sel(m.id, modeOf(s))}${m.disabled ? ' disabled' : ''}>${m.title}${m.disabled ? ' (places only)' : ''}</option>`).join('')}</select>
      <p class="hint">AI notes need a Photo question in the form (✎ Form). Points already added keep what they have.</p>
      <label class="toggle"><input type="checkbox" id="e-saver"${s.data_saver ? ' checked' : ''}> <span><strong>Data saver</strong><span class="hint">Smaller photos (about 150 KB instead of 300 KB), for paid or weak mobile data.</span></span></label>
      <label for="e-year">Data year <span class="hint">(optional)</span></label><input id="e-year" inputmode="numeric" value="${S.meta.data_year ?? ''}" />
      <label for="e-ref-search">Reference layer</label>
      <div id="e-refnow">${s.reference_layer ? `<div class="link-box"><code>${escapeHtml(s.reference_layer.id)}</code><button type="button" id="e-ref-remove">Remove</button></div>` : '<p class="hint">None.</p>'}</div>
      <input id="e-ref-search" placeholder="Browse layers, or type to filter…" autocomplete="off" />
      <div id="e-ref-results" class="ref-results"></div>
      <label${locked ? '' : ' for="e-license"'}>Licence</label>
      ${locked ? `<p class="hint">${escapeHtml(S.meta.license)}, locked now the map has points.</p>` : `<select id="e-license">${OPEN_LICENCES.map(([id, l]) => `<option value="${id}"${sel(id, S.meta.license)}>${l}</option>`).join('')}</select>`}`,
  { form: 'editform', back: 'e-cancel', primary: ['e-save', 'Save settings'] });

  focusSheet(panel);

  // reference change: undefined = leave as-is; null = remove; RefLayer = replace
  let refChange: RefLayer | null | undefined;
  const refNow = document.getElementById('e-refnow')!;
  (document.getElementById('e-ref-remove') as HTMLButtonElement | null)?.addEventListener('click', () => {
    refChange = null; refNow.innerHTML = '<p class="hint">Will be removed on save.</p>';
  });
  const results = document.getElementById('e-ref-results')!;
  const searchEl = document.getElementById('e-ref-search') as HTMLInputElement;
  mountLayerPicker(searchEl, results, (l) => {
    refChange = l; results.innerHTML = ''; searchEl.value = '';
    refNow.innerHTML = `<div class="link-box"><code>${escapeHtml(l.label)}</code></div>`;
  });

  (document.getElementById('e-cancel') as HTMLButtonElement).onclick = () => void manageSheet('#edit-settings');
  (document.getElementById('e-save') as HTMLButtonElement).onclick = async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    if (!(document.getElementById('editform') as HTMLFormElement).reportValidity()) return;
    const year = readDataYear((document.getElementById('e-year') as HTMLInputElement).value);
    if (!year.ok) { toast(year.error, 'error'); document.getElementById('e-year')!.focus(); return; }
    const patch: Record<string, unknown> = {
      base_rev: S.meta.settings_rev, // saved only over the settings this sheet shows
      name: (document.getElementById('e-name') as HTMLInputElement).value,
      purpose: (document.getElementById('e-purpose') as HTMLTextAreaElement).value,
      description: (document.getElementById('e-desc') as HTMLInputElement).value,
      category: (document.getElementById('e-category') as HTMLSelectElement).value,
      data_year: year.value,
      mode: (document.getElementById('e-mode') as HTMLSelectElement).value,
      data_saver: (document.getElementById('e-saver') as HTMLInputElement).checked,
    };
    if (!locked) patch.license = (document.getElementById('e-license') as HTMLSelectElement).value;
    if (refChange !== undefined) patch.reference_layer = refChange ? { id: refChange.id, pmtiles_url: refChange.pmtiles_url } : null;
    // Only a reference-overlay change needs a reload to re-style the map; the
    // basemap is a per-viewer runtime switch, not an author setting.
    const mapChanged = refChange !== undefined;
    await busy(btn, async () => {
      try {
        await apiJson(`/collections/${S.ctx.id}`, S.ctx.token, { method: 'PATCH', body: JSON.stringify(patch) });
      } catch (e) {
        if (!(await reloadedAfterConflict(e))) throw e;
        void editSettings(); // the sheet again, with what was saved meanwhile
        return;
      }
      toast('Settings saved ✓');
      if (mapChanged) { location.reload(); return; } // reload to apply the new basemap/overlay
      S.meta = await apiJson<Meta>(`/collections/${S.ctx.id}`, S.ctx.token);
      // Reflect a rename in the topbar AND the saved "Your maps" list (localStorage
      // was the stale surface — it doesn't re-read the server on refresh).
      const nameEl = document.querySelector('.topbar span');
      if (nameEl) nameEl.textContent = S.meta.name;
      rememberMap(S.ctx.id, S.meta.name, 'owner', location.href);
      void manageSheet();
    });
  };
}

/** A save refused because the settings changed since they were loaded (409):
 *  load them again and say so. True when that is what happened. */
async function reloadedAfterConflict(e: unknown): Promise<boolean> {
  if (!(e instanceof ApiError && e.status === 409)) return false;
  S.meta = await apiJson<Meta>(`/collections/${S.ctx.id}`, S.ctx.token);
  toast(e.message, 'error');
  return true;
}

// Admin "Edit form": change the form of a map that already has points. The
// builder checks every change against all the saved points (the server checks
// again on save): options the points use stay, new options and fields can be
// added, and a field is hidden rather than removed so no collected data is lost.
export async function editFormSheet(): Promise<void> {
  const { mountSchemaBuilder } = await import('../schema-builder'); // admin-only code, loaded on demand
  const panel = document.getElementById('panel')!;
  panel.innerHTML = sheetHtml('<p class="hint">Loading the points to check the form against…</p>');
  let points: Record<string, unknown>[];
  try {
    points = (await allRecords<{ properties: Record<string, unknown> }>()).map((f) => f.properties);
  } catch (e) { toast(loadErrorText(e), 'error'); void manageSheet(); return; }
  const n = points.length;
  const byKey = new Map<string, unknown[]>(); // each field's values, read once
  const valuesOf = (k: string): unknown[] => {
    let v = byKey.get(k);
    if (!v) byKey.set(k, (v = points.map((p) => p[k])));
    return v;
  };
  panel.innerHTML = sheetHtml(`
      <strong ${SHEET_TITLE}>Edit form</strong>
      <p class="hint">${n ? `Checked against the map's ${plural(n, 'point')}. You can add options and fields; options the points use stay, and a field can be hidden (its data is kept) but not removed.` : 'The map has no points yet, so the form can change freely.'}</p>
      <div id="ef-builder"></div>
      <div id="ef-result" aria-live="polite"></div>`,
  { back: 'ef-cancel', primary: ['ef-save', 'Save form'] });
  const builder = mountSchemaBuilder(document.getElementById('ef-builder')!, S.meta.schema.fields as BuilderField[], {
    data: { noun: 'point', values: (f) => valuesOf(f.key) },
    existing: n > 0,
  });
  focusSheet(panel);
  (document.getElementById('ef-cancel') as HTMLButtonElement).onclick = () => void manageSheet('#edit-form');
  (document.getElementById('ef-save') as HTMLButtonElement).onclick = async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const out = document.getElementById('ef-result')!;
    btn.disabled = true;
    try {
      await apiJson(`/collections/${S.ctx.id}/fields`, S.ctx.token, { method: 'PATCH', body: JSON.stringify({ fields: builder.getFields(), base_rev: S.meta.settings_rev }) });
      S.meta = await apiJson<Meta>(`/collections/${S.ctx.id}`, S.ctx.token);
      toast('Form saved ✓');
      void manageSheet();
    } catch (e) {
      // Saved meanwhile from another tab or device: the builder again, on that form.
      if (await reloadedAfterConflict(e).catch(() => false)) { void editFormSheet(); return; }
      const body = e instanceof ApiError ? e.body : {};
      const problems = (body.problems as { reason: string; count: number }[] | undefined) ?? [];
      out.innerHTML = `<div class="notice"><div><strong>Not saved: ${escapeHtml((e as Error).message)}.</strong>
        ${problems.length ? `<ul class="reasons">${problems.map((p) => `<li>${escapeHtml(p.reason)} (${p.count})</li>`).join('')}</ul>` : ''}
        ${body.attempt_id ? `<p class="hint">Reference: <code>${escapeHtml(String(body.attempt_id))}</code></p>` : ''}</div></div>`;
      btn.disabled = false;
    }
  };
}
