// One value in a map pop-up. Photos from a collect map (published as links to
// collect.bharatlas.com) show as small pictures that open the full photo; every
// other value is escaped text.
import { knownLabel } from './column-label';
import { SHAPE_STAT_RX } from './shape-fields';
import { escapeHtml } from './util';

const PHOTO = /^https:\/\/collect\.bharatlas\.com\/api\/collect\/v1\/photos\/ph_[A-Za-z0-9_-]{10,40}$/;

/** Collect photo links in a value: one link, a list, or a list as JSON text (tile attributes). */
export function collectPhotoUrls(v: unknown): string[] {
  let list: unknown = v;
  if (typeof v === 'string' && v.startsWith('[')) {
    try { list = JSON.parse(v); } catch { return []; }
  }
  const items = Array.isArray(list) ? list : [list];
  return items.length && items.every((x) => typeof x === 'string' && PHOTO.test(x)) ? (items as string[]) : [];
}

export function popupValueHtml(v: unknown): string {
  const photos = collectPhotoUrls(v);
  if (!photos.length) return escapeHtml(String(v));
  return `<span class="geo-popup__photos">${photos.map((u, i) =>
    `<a href="${escapeHtml(u)}" target="_blank" rel="noopener"><img src="${escapeHtml(u)}" alt="Photo ${i + 1}" loading="lazy" width="72" height="72"></a>`).join('')}</span>`;
}

/** One name and value of a pop-up or details card: the plain name when we have one, as the filter asks it, with the
 *  data's own on hover; else the data's own, which may break after its underscores. */
export function popupRowHtml(k: string, v: unknown): string {
  const plain = knownLabel(k);
  const name = plain ? escapeHtml(plain) : escapeHtml(k).replace(/_+/g, '$&<wbr>');
  return `<div class="geo-popup__row"><span class="geo-popup__k"${plain ? ` title="${escapeHtml(k)}"` : ''}>${name}</span><span class="geo-popup__v">${popupValueHtml(v)}</span></div>`;
}

/** A spare row id beside the layer's own (id2). */
const SPARE_ID_RX = /^id\d$/i;

/** The fields a pop-up lists: up to `max`, skipping empty values, internal properties (a leading
 * underscore, like the overview marker `_ov`) and, unless there is nothing else, drawing fields. */
export function popupEntries(props: Record<string, unknown> | null | undefined, max: number): [string, unknown][] {
  const filled = Object.entries(props || {}).filter(([k, v]) => !k.startsWith('_') && v != null && v !== '');
  const about = filled.filter(([k]) => !SHAPE_STAT_RX.test(k) && !SPARE_ID_RX.test(k));
  return (about.length ? about : filled).slice(0, max);
}

/** A feature's identity for the pop-up: stable per feature (never the cursor
 *  position, which changed on every pixel and rebuilt the pop-up on each mousemove). */
export function popupFeatureId(f: { id?: unknown; properties?: Record<string, unknown> | null }): string | number {
  const p = f.properties;
  return (f.id as string | number | undefined)
    ?? (p?.OBJECTID as string | number | undefined)
    ?? (p?.objectid as string | number | undefined)
    ?? (p?.vil_lgd as string | number | undefined)
    ?? (p?.soi_code as string | number | undefined)
    ?? JSON.stringify(p ?? {});
}
