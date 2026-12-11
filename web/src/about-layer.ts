// The "About this layer" panel on the map screen: the answer first (what it
// is, how many, who published it, under which licence, when), then every
// download with its size and, for ward maps, the ward list. Pure HTML from the
// inlined catalog entry, so it works on a direct /view load and when a layer
// is opened from the home page. The ward list is folded (ward-list.ts); the
// full table is the page's server-rendered article.
import { availableDownloads, fmtBytes, HINTS } from './format-hints';
import { dlProxyUrl } from '../../shared/downloads.mjs';
import { escapeHtml as esc, fmtDate } from '../../shared/format.mjs';
import type { WardIndex } from '../functions/lib/view-dataset';
import { wardListHtml } from './ward-list';
import { licenceBadgeHtml, layerIsNonCommercial } from '../../shared/licences.mjs';
import { requestedByAboutHtml, supportedByAboutHtml, supportLinkHtml } from '../../shared/requested-by.mjs';
import { feedbackHtml } from './layer-feedback';

type Fmt = { url: string; bytes: number | null } | null | undefined; // a file of unknown size has bytes: null (catalog)
type TableFile = { url: string; bytes: number | null } | null | undefined;
export type AboutLayer = {
  id: string; source?: string; licence?: string; non_commercial?: boolean; rows?: number | null; fetched_at?: string;
  description?: string; notes?: string; requested_by?: { name?: string; handle?: string; anonymous?: boolean; line?: string; url?: string; logo?: string } | null;
  supported_by?: { name?: string; url?: string; until?: string }[] | null;
  provenance?: string;
  parquet?: Fmt; pmtiles?: Fmt; geojson?: Fmt; kml?: Fmt; shapefile?: Fmt;
  /** Tables without geometry that ship with the layer (catalog-api.ts LayerTable). */
  tables?: { title: string; csv?: TableFile; parquet?: TableFile }[];
};
export type AboutMeta = { description?: string } | undefined;

type DownloadRow = { fmt?: string; url: string; label: string; bytes: number | null; hint: string; recommended?: boolean; rows?: number | null };
// A KML carries its size and rows, so one too big for Google My Maps is asked about first (kml-check.ts).
const kmlAttrs = (d: DownloadRow): string =>
  d.fmt === 'kml' ? ` data-fmt="kml" data-bytes="${d.bytes ?? ''}" data-rows="${d.rows ?? ''}"` : '';

const downloadRowHtml = (d: DownloadRow): string =>
  `<a class="map-popover__item" href="${esc(d.url)}" download${kmlAttrs(d)}>` +
  `<span class="map-popover__fmt">${esc(d.label)}${d.recommended ? ' <em class="dl-rec">recommended</em>' : ''}</span>` +
  `<span class="map-popover__size">${esc(fmtBytes(d.bytes))}</span>` +
  `<span class="map-popover__hint">${esc(d.hint)}</span></a>`;

/** The layer's downloads as rows (format, size, what it opens in), Parquet
 *  marked recommended: the one list the About panel and the Download menu show. */
export function downloadListHtml(layer: AboutLayer): string {
  return availableDownloads(layer).map((d) => downloadRowHtml({ ...d, recommended: d.fmt === 'parquet', rows: layer.rows })).join('');
}

const TABLE_FORMATS = [
  { fmt: 'csv', label: 'CSV', hint: 'spreadsheets · Excel, LibreOffice' },
  { fmt: 'parquet', ...HINTS.parquet },
] as const;

/** Each table that ships with the layer: a heading, then its CSV and Parquet with their sizes. */
export function tableDownloadsHtml(layer: AboutLayer): string {
  return (layer.tables ?? []).map((t) => {
    const rows = TABLE_FORMATS.flatMap(({ fmt, label, hint }) => {
      const f = t[fmt];
      return f?.url ? [downloadRowHtml({ url: dlProxyUrl(f.url, fmt), label, bytes: f.bytes, hint })] : [];
    }).join('');
    return rows ? `<h3 class="about-panel__h">Table: ${esc(t.title)}</h3><div class="about-panel__dl">${rows}</div>` : '';
  }).join('');
}

/** The heading: the layer's card title and count noun (layer-display.ts layerHeading). */
export function aboutLayerHtml({ layer, meta, heading, wardIndex }: {
  layer: AboutLayer; meta: AboutMeta; heading: { title: string; unit: string }; wardIndex?: WardIndex | null;
}): string {
  const facts = [
    // The count and the date stay whole on one line ("Updated 26 Apr 2026", not "26 / Apr 2026").
    layer.rows != null ? `<span class="about-panel__nowrap"><strong>${layer.rows.toLocaleString('en-IN')}</strong> ${esc(heading.unit)}</span>` : '',
    layer.source ? `Source: ${esc(layer.source)}` : '',
    layer.fetched_at ? `<span class="about-panel__nowrap">Updated <time datetime="${esc(layer.fetched_at.slice(0, 10))}">${fmtDate(layer.fetched_at)}</time></span>` : '',
  ].filter(Boolean).join(' · ');
  const desc = meta?.description || layer.description || layer.notes || '';
  const downloads = downloadListHtml(layer);
  return `<h2 class="about-panel__title" id="about-title">${esc(heading.title)}</h2>` +
    `<p class="about-panel__facts">${facts}</p>` +
    // Filled live by map.ts from /api/v1/usage: downloads and API/MCP queries.
    `<p class="about-panel__usage" data-usage hidden></p>` +
    (layer.licence ? `<p class="about-panel__lic">${licenceBadgeHtml(layer.licence, layerIsNonCommercial(layer))}</p>` : '') +
    requestedByAboutHtml(layer) +
    supportedByAboutHtml(layer) +
    (desc ? `<p class="about-panel__desc">${esc(desc)}</p>` : '') +
    // Useful and Report a problem (layer-feedback.ts): filled and wired by map.ts when the panel first shows.
    feedbackHtml() +
    (downloads ? `<h3 class="about-panel__h">Download</h3><div class="about-panel__dl">${downloads}</div>` : '') +
    tableDownloadsHtml(layer) +
    supportLinkHtml(layer) +
    // Its own slot: the ward list arrives later and fills just this (focus stays put).
    `<div data-ward-slot>${wardTableHtml(wardIndex)}</div>`;
}

/** The ward list (a ward map's index, folded), or '' when there is none. */
export function wardTableHtml(wardIndex?: WardIndex | null): string {
  return wardListHtml(wardIndex);
}
