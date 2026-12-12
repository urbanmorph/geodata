// The map bar's content for a layer: its trail, title and meta line, and which
// toolbar items show. map.ts fills the bar from this when a layer opens; the
// /view/<id> Pages Function writes the same into the page (mapBarEdits), so the
// bar has its final size at first paint and the map under it doesn't jump when
// the map's code and the catalog arrive (layout shift at tablet widths).
import { layerHeading, type LayerHeading } from './layer-display';
import { resolveLocateConfig } from './locate-config';
import { breadcrumbsHtml, layerTrail } from '../../shared/breadcrumbs.mjs';
import { escapeHtml } from '../../shared/format.mjs';
import type { LevelMeta } from '../functions/lib/view-dataset';

type BarLayer = Parameters<typeof layerHeading>[0] & {
  category?: string | null;
  parquet?: { url?: string } | null;
};
type BarCatalog = {
  level_meta?: Record<string, LevelMeta & { locate_label?: string | null; locate_mode?: string | null }>;
  layers?: readonly Parameters<typeof layerHeading>[2][number][];
  categories?: Record<string, string>;
};

export type MapBar = {
  heading: LayerHeading;
  crumbsHtml: string;
  /** The Filter item shows for layers with parquet. */
  filter: boolean;
  /** The locate item's label, or null when the layer has none. */
  locateLabel: string | null;
};

export function mapBar(layer: BarLayer, cat: BarCatalog): MapBar {
  const heading = layerHeading(layer, cat.level_meta, cat.layers ?? []);
  return {
    heading,
    crumbsHtml: breadcrumbsHtml(layerTrail({ id: layer.id, category: layer.category ?? undefined }, heading.title, cat.categories), { className: 'crumbs map-crumbs' }),
    filter: !!layer.parquet?.url,
    locateLabel: resolveLocateConfig(layer, cat.level_meta?.[layer.id])?.label ?? null,
  };
}

/** The bar's title: the layer's name, then its meta line (hidden on phones). */
export function mapTitleHtml(heading: LayerHeading): string {
  return `<span class="map-title__name">${escapeHtml(heading.title)}</span> <span class="map-title__meta">${escapeHtml(heading.meta)}</span>`;
}

export type MapBarEdit = [selector: string, edit: { html?: string; text?: string; addClass?: string; attr?: [string, string] }];

/** The bar as edits to the page's overlay markup (index.template.html), for the edge's HTMLRewriter. */
export function mapBarEdits(bar: MapBar): MapBarEdit[] {
  const show = (id: string): MapBarEdit => [`#${id}`, { addClass: 'shown' }];
  const edits: MapBarEdit[] = [
    ['#map-crumbs', { html: bar.crumbsHtml }],
    ['#map-title', { html: mapTitleHtml(bar.heading) }],
    show('map-about'),
    show('map-basemap'),
    show('map-download'),
  ];
  if (bar.filter) edits.push(show('map-filter'));
  if (bar.locateLabel) {
    edits.push(['#map-locate', { addClass: 'shown', attr: ['aria-label', bar.locateLabel] }]);
    edits.push(['#map-locate .tb-label', { text: bar.locateLabel }]);
  }
  return edits;
}
