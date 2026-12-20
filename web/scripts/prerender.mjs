// Build-time prerender: produce one large card per admin level.
// Zero JS needed to read or navigate the catalog.
import { mkdir, readFile, rm, writeFile } from 'node:fs/promises';
import { fetchLiveCounts, bakedCounts, countFor as layerCount, mostDownloaded } from './download-counts.mjs';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execSync, execFileSync } from 'node:child_process';
import { TOKENS, MAP_TOKENS, renderNav, FOOTER, DROP_OVERLAY_CSS } from './shared-chrome.mjs';
import { escapeHtml as esc, fmtBytes, fmtCount, fmtDate, fmtInt, plural, unescapeHtml } from '../../shared/format.mjs';
import { licenceBadgeHtml, layerIsNonCommercial, NC_LABEL, OPEN_DATA_NOTE, OPEN_LICENCES } from '../../shared/licences.mjs';
import { THEMES } from '../../shared/themes.mjs';
import { themeOptionsHtml, licenceOptionsHtml } from './form-options.mjs';
import { usefulButtonHtml } from '../../shared/useful.mjs';
import { requestedByTagHtml, requestedFirst } from '../../shared/requested-by.mjs';
import { viewMapLink, wholeFileBytes, inlineMapLink } from '../../shared/large-load.mjs';
import { brandMarkSvg, PUBLISHER_LD } from '../../shared/brand.mjs';
import { STATIC_PAGES, releasePages, urlset, SITE_ORIGIN as ORIGIN } from '../../shared/sitemap.mjs';
import { LEVEL_META as BUILTIN_LEVEL_META, pickPrimary } from '../../shared/level-meta.mjs';
import { THEME_DESC, THEME_GLYPH, themeDesc } from './themes.mjs';
import { REALMS, realmOf } from '../../shared/realms.mjs';
import { indiaMapHtml } from './india-map.mjs';
import { WARD_BBOXES } from '../functions/lib/ward-bboxes.ts';
import { WARD_PLACES } from '../functions/lib/ward-places.ts';
import { DEFAULT_LOCATE_LAYERS } from '../functions/lib/locate-layers.ts';
import { openapiFor } from '../functions/lib/openapi.ts';
import { fillTemplate } from './fill-template.mjs';
import { minifyInlineStyles as minifyCss } from './minify-inline-css.mjs';
import { designPageBody } from './design-page.mjs';
import { gatePointProfiles, POINT_PROFILE_FAQ, POINT_PROFILE_CREDITS } from './point-profiles.mjs';
import { ogImage } from './og-image-url.mjs';
import { communityFetchFailed, COMMUNITY_FETCH_TIMEOUT_MS } from './community-fetch.mjs';
import { seoHead, crumbs, HEAD_ICONS } from './seo-head.mjs';
import { trailOf } from '../../shared/breadcrumbs.mjs';
import { fetchUsageTotals, usageBlockHtml, homeUsageSuffix } from './usage-totals.mjs';
import { docsStats, layerTotal } from './docs-stats.mjs';
import { renderCommunityActions, channelOf, CHANNEL_LABEL } from './community-card.mjs';
import { expandAliases, buildBodyHaystack, buildPrimaryHaystack, townWords } from '../../shared/search.mjs';
import { publicCatalogJson } from './public-catalog.mjs';
import { availableDownloads } from '../src/format-hints.ts';
import { buildWardNames } from '../src/ward-names.ts';
import { buildTownIndex, buildWardShards } from '../src/town-names.ts';
import { turnstileSiteKey } from './turnstile-key.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = resolve(HERE, '..');
const ROOT = resolve(WEB, '..');

// Each page keeps only the tokens it reads (minify-inline-css.mjs), plus those the
// site's scripts write into markup at run time (var(--x) in web/src and shared/).
const SCRIPT_TOKENS = new Set(['src', '../shared'].flatMap((dir) =>
  readdirSync(resolve(WEB, dir)).filter((f) => /\.(ts|mjs)$/.test(f) && f !== 'tokens.mjs')
    .flatMap((f) => [...readFileSync(resolve(WEB, dir, f), 'utf8').matchAll(/var\((--[\w-]+)/g)].map((m) => m[1]))));
const minifyInlineStyles = (html) => minifyCss(html, { keepTokens: SCRIPT_TOKENS });

// The point lookups (/api/v1/ground, /api/v1/surface, MCP ground_at and surface_at) stay out of every
// page until the release gate passes: POINT_PROFILES=on at build time shows their docs, FAQ and credits.
const POINT_PROFILES = process.env.POINT_PROFILES === 'on';

const catalogPath = resolve(ROOT, 'catalog.json');
if (!existsSync(catalogPath)) {
  console.error('catalog.json not found at', catalogPath, '(the tracked catalog.json at the repo root)');
  process.exit(1);
}
const catalog = JSON.parse(await readFile(catalogPath, 'utf8'));
// The search index (/layer-index.json): one entry per /layers row, in row
// order, pushed by renderRow / renderCommunityCard from the same values the row
// shows. The home search and the /layers filter both read it (by id, `i`).
const layerIndex = [];
// Live download counts (falls back to the catalog snapshot if unreachable).
const liveCounts = await fetchLiveCounts();
const dlCounts = bakedCounts(catalog, liveCounts);
console.log(`download counts: ${liveCounts ? 'live' : 'catalog snapshot'} (total ${dlCounts.total})`);
// Each layer's dated releases (scripts/release.py) go into the served catalog as `versions`.
const releaseIndex = JSON.parse(await readFile(resolve(WEB, 'public', 'releases', 'index.json'), 'utf8'));
await writeFile(resolve(WEB, 'public', 'catalog.json'), publicCatalogJson(catalog, releaseIndex));

// How many layers /api/v1/locate checks by default (the FAQ copy on /docs and /mcp).
const LOCATE_N = DEFAULT_LOCATE_LAYERS.length;

// Per-level labels and descriptions live in shared/level-meta.mjs (the /view
// page reads the same entries); a copy here so ingested levels can join it.
const LEVEL_META = { ...BUILTIN_LEVEL_META };
// Hardcoded display order for built-in levels — externally ingested layers
// are appended via merge() below, in catalog.level_order sequence.
const BUILTIN_LEVEL_ORDER = [
  'country',
  'state', 'district', 'subdistrict', 'block', 'panchayat', 'village',
  'parliament_constituency', 'assembly_constituency',
  'high_court', 'ngt_zone', 'nclt_bench',
  'pincode',
  'seismic_zone',
  'dam', 'reservoir',
  'airport', 'national_highway',
  'health_facility',
  'wildlife', 'eco_zone', 'forest',
  'ramsar', 'wetland',
  'river_basin', 'river_subbasin', 'river',
  'flood_event',
];

// Merge externally-ingested level metadata + order from catalog.json.
// Hardcoded LEVEL_META entries take precedence; manifest entries fill
// gaps for ingested layers. LEVEL_ORDER = builtin first, then external
// in their declared order.
const externalMeta = catalog.level_meta || {};
for (const [lvl, m] of Object.entries(externalMeta)) {
  if (!LEVEL_META[lvl]) {
    LEVEL_META[lvl] = {
      label: m.label,
      unit: m.unit || 'features',
      description: m.description,
    };
  }
}
const externalLevels = (catalog.level_order || []).filter(
  (lvl) => !BUILTIN_LEVEL_ORDER.includes(lvl),
);
const LEVEL_ORDER = [...BUILTIN_LEVEL_ORDER, ...externalLevels];

// Themes: catalog.categories is the one list, in display order. A layer or
// submission whose category isn't in it counts as 'other' (catOf), so the
// sections, their counts and the theme index agree.
const CATEGORY_ORDER = Object.keys(catalog.categories || {});
// The towns of the all-India ward map (scripts/build_town_index.py): its search words, and the town answer.
const TOWN_INDEX = JSON.parse(readFileSync(resolve(ROOT, 'shared', 'town_index.json'), 'utf8'));
const TOWN_WORDS = townWords(TOWN_INDEX);
const catOf = (c) => (c && CATEGORY_ORDER.includes(c) ? c : 'other');

// Search-index alias dictionary + haystack builders live in
// shared/search.mjs so they have a red-green unit test
// (web/tests/search-aliases.test.ts) and can fold per-layer `tags` into the
// body. expandAliases / buildBodyHaystack are imported at the top.

// Available download formats as a space-joined haystack token list.
// Reflects what the catalog card actually advertises so search ("kml",
// "shapefile") surfaces cards that ship those formats directly.
function formatTokens(layer) {
  const t = [];
  if (layer.parquet?.url) t.push('parquet');
  if (layer.pmtiles?.url) t.push('pmtiles', 'vector tiles');
  if (layer.geojson?.url) t.push('geojson');
  if (layer.kml?.url) t.push('kml', 'google earth');
  if (layer.shapefile?.url) t.push('shapefile', 'shp', 'qgis');
  // Viewer offers in-browser conversion for any parquet layer too —
  // surface 'kml'/'geojson' even when not baked, so search-by-format
  // doesn't hide layers whose downloads route through the viewer.
  if (layer.parquet?.url && !layer.kml?.url) t.push('kml');
  if (layer.parquet?.url && !layer.geojson?.url) t.push('geojson');
  return t.join(' ');
}

// A layer's downloads (format-hints.ts, the same list the map's Download menu
// shows) with their baked counts: one entry of /layer-dl/<row id>.json, which
// src/layer-downloads.ts renders when the row opens. `fmt` is the counted format.
// A KML also carries the layer's rows and map, for the Google My Maps check (src/kml-check.ts).
const downloadLinks = (layer) =>
  availableDownloads(layer).map(({ fmt, url, bytes }) => ({ fmt, url, bytes, count: layerCount(dlCounts, layer.id, fmt),
    ...(fmt === 'kml' ? { rows: layer.rows ?? null, ...(layer.pmtiles?.url || layer.geojson?.url ? { map: `/view/${layer.id}` } : {}) } : {}) }));
// Each row's download file, by row id (its level), written next to layer-index.json.
const rowDownloads = new Map();
/** "1,234 villages": a layer's row count in its level's unit, or '' when unknown. Not escaped. */
const rowsText = (layer, meta) => (layer.rows != null ? `${fmtInt(layer.rows)} ${meta.unit || 'features'}` : '');

// A row's title is clamped to two lines: a tooltip spells out one that could be cut (long, or
// sharing its lines with a badge). Short titles go without, which keeps /layers in its budget.
const TITLE_TIP_MIN = 30;
const titleTip = (label, hasBadge) => (hasBadge || label.length > TITLE_TIP_MIN ? ` title="${esc(label)}"` : '');

function renderRow(level, layersForLevel, opts = {}) {
  const meta = LEVEL_META[level];
  if (!meta) return '';
  const primary = pickPrimary(layersForLevel);
  const hasOthers = layersForLevel.length > 1;
  const collapsed = opts.collapsed ? ' row--collapsed' : '';

  const viewable = !!(primary.pmtiles?.url || primary.geojson?.url);
  // Only LGD layers carry the code chain that powers the in-viewer state filter.
  const filterable = viewable && primary.source === 'LGD';
  // v4.7: link to the canonical /view/<id> path. Edge function serves the
  // home HTML with layer-specific OG meta; main.ts opens the map on load.
  const viewBtn = viewable
    ? viewMapLink(`/view/${primary.id}`, wholeFileBytes(primary), 'btn btn--line btn-primary', 'View map')
    : `<span class="btn-primary disabled" title="No map for this layer">no map</span>`;

  // The links load when the row opens (about 15 KB gzipped off /layers); the
  // page keeps a link to the map page, whose Download menu works without them.
  const rowDl = Object.fromEntries(layersForLevel.map((l) => [l.id, downloadLinks(l)]));
  const hasDownloads = rowDl[primary.id].length > 0;
  if (Object.values(rowDl).some((d) => d.length)) {
    if (!/^[a-z0-9_]+$/.test(level)) throw new Error(`row id "${level}" is not a plain file name for /layer-dl/`);
    rowDownloads.set(level, rowDl);
  }

  // Iterate the full layer list (primary stays in its natural slot) and tag
  // the primary row inline so we don't rebuild the array. Each layer's links
  // fill its data-dl slot when the row opens.
  const altSection = hasOthers
    ? `<details class="alt">
        <summary>compare sources: ${layersForLevel.map((o) => esc(o.source)).join(' · ')}</summary>
        <div class="alt__list">
          ${layersForLevel
            .map((o) => {
              const isPrimary = o === primary;
              return `<div class="alt__row${isPrimary ? ' alt__row--primary' : ''}">
                <span class="src">${esc(o.source)}${isPrimary ? ' <span class="tag">primary</span>' : ''}</span>
                <span class="meta">${[esc(rowsText(o, meta)), esc(o.notes || '')].filter(Boolean).join(' · ')}</span>
                <span class="links" data-dl="${esc(o.id)}"></span>
              </div>`;
            })
            .join('')}
        </div>
      </details>`
    : '';

  const nc = layerIsNonCommercial(primary);
  const reqTag = requestedByTagHtml(primary); // "Requested by <name>", or '' (shared/requested-by.mjs)

  // Viewer-hint message adapts to what's already on the card:
  // - If geojson/kml/shp are baked whole-layer, the hint is just about state slicing.
  // - Otherwise it still advertises the in-viewer instant-convert path.
  const hasBakedDerivative = !!(primary.geojson?.url || primary.kml?.url || primary.shapefile?.url);
  const viewerHint = filterable
    ? (hasBakedDerivative
      ? `<p class="row__viewer-hint">↳ Inside the viewer: slice by state for a single-state subset (full-layer downloads above are India-wide)</p>`
      : `<p class="row__viewer-hint">↳ Inside the viewer: slice by state · instant download as <strong>GeoJSON</strong> (QGIS, web) or <strong>KML</strong> (Google Earth & Maps)</p>`)
    : '';

  // Show alternate sources for the same level inline. This signals plurality
  // at-a-glance — no single source is "the truth" for boundaries / names.
  // Clicking jumps to /view/<id> for that source's version. See terms.html
  // "Limitation of liability" for the editorial position on disputed depictions.
  //
  // Filter to map-renderable sources only (pmtiles or geojson). Parquet-only
  // alternates (some SOI / Bhuvan layers) still exist in the data; their
  // downloads surface in the <details class="alt"> "compare sources" block
  // below. The inline "also:" list is exclusively for "you can view this".
  const altSources = layersForLevel
    .filter((l) => l !== primary && (l.pmtiles?.url || l.geojson?.url))
    .map((l) => inlineMapLink(`/view/${l.id}`, wholeFileBytes(l), l.source));
  const sourceText = primary.attribution?.primary
    ? `Per <a href="${esc(primary.attribution.primary.url)}" target="_blank" rel="noopener">${esc(primary.attribution.primary.name)}</a>${altSources.length ? ` <span class="row__alts">also: ${altSources.join(', ')}</span>` : ''}`
    : '';
  const sourceLine = sourceText ? `<p class="row__source">${sourceText}</p>` : '';

  // Two haystacks so the client filter can do high-signal title matching
  // first, then fall back to body. Without the split, "villages" surfaced
  // Districts / Sub-districts / Blocks whose descriptions explain how they
  // join to villages. See src/catalog-filter.ts for the matcher.
  // Tags say what a layer is, so they sit with the title: "earthquake" finds the
  // seismic zones as well as the epicentres, though only one says it in its title.
  // The row's other layers lend their tags, so each is found through it.
  const primaryHaystack = buildPrimaryHaystack({ label: meta.label, level, tags: primary.tags,
    moreTags: layersForLevel.filter((l) => l !== primary).map((l) => l.tags) });
  const bodyHaystack = buildBodyHaystack({
    description: meta.description,
    attributionName: primary.attribution?.primary?.name || '',
    notes: primary.notes || '',
    source: primary.source || '',
    licence: primary.licence || '',
    category: primary.category || '',
    formats: formatTokens(primary),
    // Source codes from alt layers — so a card surfaces when searching
    // for any of its providers (e.g. "Bhuvan" on the States row).
    altSources: layersForLevel.map((l) => l.source).join(' '),
    // Per-layer search tags (groundwater, over-exploited, agro-ecological…).
    tags: primary.tags,
    // The towns it holds ("Panaji" finds the all-India ward map).
    places: TOWN_WORDS[primary.id] || '',
  });

  const sub = [rowsText(primary, meta), primary.source].filter(Boolean).join(' · ');
  layerIndex.push({ i: primary.id, p: primaryHaystack, b: bodyHaystack, t: meta.label, s: sub, h: viewable ? `/view/${primary.id}` : `/layers#${level}`, n: layersForLevel.length });
  const dataAttrs = [
    `data-id="${esc(primary.id)}"`,
    `data-layers="${layersForLevel.length}"`,
  ].join(' ');

  // Compact list layout — one-line entry per layer. Description, source,
  // licence, freshness, alt sources reveal on click via <details>.
  // Summary: title · source · count+unit · actions. All columns are
  // fixed-width except actions; the title column is capped so source/count
  // line up vertically across rows.
  const countDisplay = primary.rows != null
    ? `<span class="row__num">${fmtInt(primary.rows)}</span><span class="row__unit">${esc(meta.unit || '')}</span>`
    : '<span class="row__num">n/a</span>';
  const updated = primary.fetched_at?.slice(0, 10);
  // row__actions lives OUTSIDE <summary> so the interactive <a> links inside
  // don't violate HTML semantics (interactive descendants of an interactive
  // element). row__head is the visible grid: details on the left, actions on
  // the right. Click on title → toggles details. Click on actions → navigates
  // / downloads without toggling. See task #65 background for full rationale.
  return `<section class="row row--curated row--compact${collapsed}" id="${esc(level)}" ${dataAttrs}>
      <div class="row__head">
        <details class="row__details">
          <summary class="row__summary">
            <span class="row__title"${titleTip(meta.label, nc || reqTag)}><span class="row__name">${esc(meta.label)}</span>${nc ? ` <span class="badge lic-badge lic-badge--nc">${NC_LABEL}</span>` : ''}${reqTag ? ` ${reqTag}` : ''}</span>
            <span class="row__source" title="${esc(primary.attribution?.primary?.name || primary.source)}">${esc(primary.source)}</span>
            <span class="row__count">${countDisplay}</span>
          </summary>
          <div class="row__expand">
            <p class="row__desc">${esc(meta.description)}</p>
            ${sourceLine}
            ${primary.licence ? `<p class="row__lic-line">Licence: ${licenceBadgeHtml(primary.licence, nc)}</p>` : ''}
            ${updated ? `<p class="row__updated">Updated: <time datetime="${esc(updated)}">${esc(updated)}</time></p>` : ''}
            ${hasDownloads ? `<p class="row__downloads"><a href="/view/${esc(primary.id)}">Downloads on the map page</a></p>` : ''}
            ${viewerHint}
            ${altSection}
          </div>
        </details>
        <div class="row__actions">
          ${viewBtn}
        </div>
      </div>
    </section>`;
}

// Group layers by level (used by renderRow's primary + alternates logic).
const byLevel = {};
for (const l of catalog.layers) {
  // Community-baked layers (c_<id>, provenance:'community') render via the
  // community-card path, never as a curated level row. They have no admin
  // level, so keep them out of byLevel entirely — this isolates them from
  // every curated loop (rows, JSON-LD, category counts) in one place.
  if (l.provenance === 'community') continue;
  (byLevel[l.level] ||= []).push(l);
}

// Determine the category and /layers realm for each level (taken from its primary layer).
const categoryByLevel = {};
const realmByLevel = {};
for (const lvl of Object.keys(byLevel)) {
  const primary = pickPrimary(byLevel[lvl]);
  categoryByLevel[lvl] = catOf(primary.category);
  realmByLevel[lvl] = realmOf(primary);
}



// SEO head for the home page: WebSite + SearchAction. Each layer's Dataset
// JSON-LD lives on its own /view/<id> page (functions/lib/view-dataset.ts).
const homeSeo = seoHead({
  title: "India's open atlas: every boundary, one search away",
  description:
    "Find your ward, district or village, or any of India's open map layers: forests, water, public money. View on a map, ask, or download. Free, no sign-up.",
  url: ORIGIN + '/',
  structuredData: {
    '@context': 'https://schema.org',
    '@graph': [
      {
        '@type': 'WebSite',
        name: 'bharatlas',
        alternateName: 'geodata',
        url: ORIGIN + '/',
        description:
          "India's open atlas: curated and community map layers from state to village and city ward, with water, environment, transport and public money. View them on a map, query them through an API or MCP server, and download them.",
        publisher: PUBLISHER_LD,
        // Sitelinks search box. ?q= is wired in src/main.ts so the
        // search input pre-fills + applies the filter on page load.
        potentialAction: {
          '@type': 'SearchAction',
          target: {
            '@type': 'EntryPoint',
            urlTemplate: ORIGIN + '/?q={search_term_string}',
          },
          'query-input': 'required name=search_term_string',
        },
      },
    ],
  },
});

// Category chips: count = layers per category. A row holds a level's primary
// source plus its alternates, so it adds byLevel[lvl].length; the site talks
// about layers everywhere (chips, section headings, the All total).
// `categoryCounts` is initialised here from visible levels; community
// submissions get added below once communityByCategory is built; chip
// HTML is rendered AFTER that so the totals are final.
const categoryCounts = {};
for (const lvl of LEVEL_ORDER) {
  if (!byLevel[lvl]?.length) continue;
  const cat = categoryByLevel[lvl];
  categoryCounts[cat] = (categoryCounts[cat] || 0) + byLevel[lvl].length;
}

// Community submissions: query D1 (local for dev, --remote for the
// deployed main build). Returns [] on failure so dev / PR builds don't
// break when wrangler / D1 aren't reachable, but warns loudly to stderr
// so CI logs surface a regression instead of shipping an empty grid.
// Validate the env var up front: any value other than 'local' or 'remote'
// (e.g. the literal string "true" produced by a botched workflow YAML
// expression) gets caught here rather than handed to wrangler as a bogus
// --flag that silently errors.
// 'fixture' (npm test) reads tests/fixtures/community.json instead of D1, so test
// builds carry community cards as production does (tests/community-fixture).
const RAW_COMMUNITY_FROM = process.env.COMMUNITY_FROM || 'local';
const COMMUNITY_FROM = ['local', 'remote', 'fixture'].includes(RAW_COMMUNITY_FROM) ? RAW_COMMUNITY_FROM : null;
if (!COMMUNITY_FROM) {
  console.warn(
    `[prerender] COMMUNITY_FROM=${JSON.stringify(RAW_COMMUNITY_FROM)} is not 'local', 'remote' or 'fixture'. ` +
    `Falling back to 'local'. Community submissions will NOT appear in this build.`,
  );
}
const COMMUNITY_SCOPE = COMMUNITY_FROM ?? 'local';
// Prefer a PATH-resolved wrangler (mise / homebrew) over npx, which has
// hit a workerd arch mismatch on this machine's npx cache.
const WRANGLER_BIN = (() => {
  try { execFileSync('which', ['wrangler'], { stdio: 'pipe' }); return 'wrangler'; }
  catch { return null; }
})();
const wranglerPrefix = WRANGLER_BIN || 'npx --yes wrangler';
// The same row shape the D1 query returns, plus the derived score.
const withScores = (rows) =>
  rows.map((r) => ({
    ...r,
    up_count: Number(r.up_count) || 0,
    down_count: Number(r.down_count) || 0,
    score: (Number(r.up_count) || 0) - (Number(r.down_count) || 0),
  }));
function fetchCommunitySubmissions() {
  if (COMMUNITY_SCOPE === 'fixture') {
    return withScores(JSON.parse(readFileSync(resolve(WEB, 'tests', 'fixtures', 'community.json'), 'utf8')));
  }
  try {
    const out = execSync(
      `${wranglerPrefix} d1 execute geodata-submissions --${COMMUNITY_SCOPE} --json --command "${
        'SELECT s.id, s.name, s.description, s.category, s.attribution, s.is_original, ' +
        's.format, s.bytes, s.feature_count, s.r2_key, s.created_at, s.collection_id, ' +
        // Useful votes are the layer's: layer_votes, layer id c_<id> (migration 0024).
        "(SELECT COUNT(*) FROM layer_votes v WHERE v.layer_id = 'c_' || s.id) AS up_count, 0 AS down_count " +
        "FROM submissions s WHERE s.status='accepted' ORDER BY s.created_at DESC LIMIT 200"
      }"`,
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], timeout: COMMUNITY_FETCH_TIMEOUT_MS },
    );
    const data = JSON.parse(out);
    const rows = withScores(data?.[0]?.results || []);
    if (COMMUNITY_SCOPE === 'remote' && rows.length === 0) {
      console.warn(
        '[prerender] community fetch (remote) returned 0 rows. ' +
        'If submissions exist in D1, this is a regression: check wrangler auth or the SQL.',
      );
    }
    return rows;
  } catch (err) {
    // Live database: stop the build (an empty grid would deploy); local: warn, build without it.
    return communityFetchFailed(COMMUNITY_SCOPE, err);
  }
}
const community = fetchCommunitySubmissions();

// Submissions a maintainer has baked into the catalog (scripts/bake_community.py)
// carry a c_<id> provenance:'community' entry with parquet/pmtiles/geojson/kml
// blocks. Those graduate from the lightweight /preview path to the full
// /view/<id> curated viewer + multi-format downloads. Key by submission id.
const bakedCommunity = new Map(
  catalog.layers
    .filter((l) => l.provenance === 'community')
    .map((l) => [String(l.id).replace(/^c_/, ''), l]),
);

function renderCommunityCard(s, opts = {}) {
  // Single-direction "Useful" voting (task #61). Display + sort key both
  // use up_count only; existing down_count rows in D1 are ignored here.
  const useful = s.up_count;
  const cat = catOf(s.category);
  const collapsed = opts.collapsed ? ' row--collapsed' : '';
  // Two-tier haystack (matches curated cards). Title is the only field
  // we trust as "this card is about X"; the rest is body. We also lift
  // 'community' and 'submission' into primary so searching either word
  // surfaces community-provenance cards alongside any curated card with
  // 'community' in its title (e.g. Community-development Blocks).
  const primaryHaystack = expandAliases([s.name || '', 'community submission'].join(' ')).toLowerCase();
  const bodyHaystack = expandAliases(
    [s.description || '', s.attribution || '', cat, s.format || ''].join(' '),
  ).toLowerCase();
  layerIndex.push({ i: s.id, p: primaryHaystack, b: bodyHaystack, t: s.name, s: `community · ${s.format}`, h: `/c/${s.id}` });
  const dataAttrs = [
    `data-id="${esc(s.id)}"`,
    `data-useful="${useful}"`,
  ].join(' ');
  const credit = s.is_original ? `original work by ${esc(s.attribution)}` : `source: ${esc(s.attribution)}`;
  // View map + Download. The action targets depend on whether the submission
  // has been baked (communityCardActions decides):
  //   unbaked → /preview on the raw R2 file + a single raw download.
  //   baked   → /view/c_<id> (the identical full curated viewer) + the curated
  //             multi-format strip from the catalog entry.
  // /api/r2/community/... is the allowlisted same-origin proxy that streams
  // the R2 object (PR-A locked the prefix down to community/*).
  const baked = bakedCommunity.get(s.id);
  return `<article class="comm-card${collapsed}${baked ? ' comm-card--baked' : ''}" ${dataAttrs}>
    <div class="comm-card__head">
      <div class="comm-card__title"><a href="/c/${esc(s.id)}">${esc(s.name)}</a><span class="badge badge--community">community</span></div>
      ${usefulButtonHtml(s.id, useful)}
    </div>
    ${s.description ? `<p class="comm-card__desc">${esc(s.description)}</p>` : ''}
    <div class="comm-card__meta">${esc(s.format)} · ${s.feature_count != null ? fmtInt(s.feature_count) + ' features · ' : ''}${credit} · <span class="comm-card__via">${esc(CHANNEL_LABEL[channelOf(s)])}</span></div>
    ${renderCommunityActions(s, baked)}
  </article>`;
}

// Group community submissions by category — they slot into their topic's
// section alongside curated layers (no separate "community" wall).
const communityByCategory = {};
for (const s of community) {
  const cat = catOf(s.category);
  (communityByCategory[cat] ||= []).push(s);
}
for (const cat of Object.keys(communityByCategory)) {
  // Newest first; consumers re-sort if they want by score.
  communityByCategory[cat].sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''));
  // Top up the chip counts so pills include community contributions.
  categoryCounts[cat] = (categoryCounts[cat] || 0) + communityByCategory[cat].length;
}

// Derive `totalLayers` from the final chip counts so the "All" chip
// matches the sum of per-category chips exactly. Build chip HTML now
// that the counts are stable.
const totalLayers = Object.values(categoryCounts).reduce((a, b) => a + b, 0);
// The same total /docs prints (docs-stats.mjs layerTotal); a gap means a level
// with layers has no row on /layers.
if (totalLayers !== layerTotal(catalog, community)) {
  console.warn(`[prerender] theme counts total ${totalLayers}, but there are ${layerTotal(catalog, community)} layers: a level is missing from LEVEL_ORDER`);
}
// Theme cards ("Browse by theme"): each links to its section on /layers.
// Each card leads with its theme's map symbol (THEME_GLYPH), like a map legend.
const legendGlyph = (id) => {
  const g = THEME_GLYPH[id] ?? THEME_GLYPH.other;
  const paint = g.fill === 'ink' ? 'class="ink"' : `fill="${g.fill}"`;
  return `<svg class="legend-glyph" viewBox="0 0 28 28" width="26" height="26" aria-hidden="true"><path d="${g.d}" ${paint}/></svg>`;
};
// Cities with a ward map (a city's vintages and alternates count once).
const WARD_CITY_COUNT = new Set(Object.values(WARD_PLACES).map((p) => p.city)).size;
// A theme card links to its section on /layers; `describe` adds the theme's line.
const themeCard = (id, name, n, href, describe = true) =>
  `<a class="theme-card" href="${href}">` +
  legendGlyph(id) +
  `<span class="theme-card__name">${esc(name)}</span><span class="theme-card__n"><span class="count">${n}</span> layer${n === 1 ? '' : 's'}</span>` +
  (describe && THEME_DESC[id] ? `<span class="theme-card__desc">${esc(themeDesc(id, WARD_CITY_COUNT))}</span>` : '') +
  `</a>`;

// /layers renders one section per realm and non-empty category. Inside each:
// curated level rows first (in LEVEL_ORDER), then community cards (newest
// first). Both are searchable via /layer-index.json.
//
// Density management: sections with > VISIBLE_LIMIT layers collapse the
// overflow under a "show all N" toggle that layers.ts wires. Per-layer
// `.row--collapsed` class hides them by default.
// Quick links under the search: the most downloaded curated layers, one per
// level (the alternates of a level would read as duplicates).
const POPULAR_N = 8;
const curatedById = new Map(catalog.layers.filter((l) => l.provenance !== 'community').map((l) => [l.id, l]));
const popularLevels = new Set();
const popularIds = mostDownloaded(dlCounts, 80, (id) => curatedById.has(id))
  .filter((id) => {
    const lvl = curatedById.get(id).level;
    if (!LEVEL_META[lvl] || popularLevels.has(lvl)) return false;
    popularLevels.add(lvl);
    return true;
  })
  .slice(0, POPULAR_N);
// "Most popular": the most downloaded layers (one per level), with their counts.
const popularHtml = popularIds.length
  ? `<section class="home-section home-browse" id="popular" aria-labelledby="popular-title">` +
    `<h2 class="section-title" id="popular-title">Most popular</h2><div class="popular-list">${popularIds
      .map((id) => {
        const l = curatedById.get(id);
        const meta = LEVEL_META[l.level];
        return `<a class="popular-item" href="/view/${esc(id)}"><span class="popular-item__name">${esc(meta.label)}</span><span class="popular-item__count">${esc(rowsText(l, meta))}</span></a>`;
      })
      .join('')}<a class="popular-item popular-item--all" href="/layers"><span class="popular-item__name">All ${totalLayers} layers</span><span aria-hidden="true">→</span></a></div></section>`
  : '';

// Quick searches under the search box: real queries people make (ward
// lookups lead search demand). The whole pool is rendered; the page shows one
// line of it, shuffled (src/home-hero.ts), and without JS the first line, so
// the first few are the best defaults. Each must find layers, and each
// "Ward N, City" must name its ward (tests/home-hero).
const QUICK_SEARCHES = [
  ['Ward 9, Ahmedabad', 'ward 9 ahmedabad'],
  ['Bengaluru wards', 'bengaluru wards'],
  ['Pincodes', 'pincode'],
  ['Villages', 'villages'],
  ['MGNREGA', 'mgnrega'],
  ['Groundwater', 'groundwater'],
  ['Ward 100, Delhi', 'ward 100 delhi'],
  ['Ward 50, Hyderabad', 'ward 50 hyderabad'],
  ['Ward 30, Lucknow', 'ward 30 lucknow'],
  ['Ward 8, Indore', 'ward 8 indore'],
  ['Ward 20, Pune', 'ward 20 pune'],
  ['Mumbai wards', 'mumbai wards'],
  ['Chennai wards', 'chennai wards'],
  ['Kolkata wards', 'kolkata wards'],
  ['Forests', 'forests'],
  ['Rivers', 'rivers'],
  ['Hospitals', 'hospitals'],
  ['Schools', 'schools'],
  ['Railways', 'railways'],
  ['Seismic zones', 'seismic zones'],
  ['Aquifers', 'aquifers'],
  ['National highways', 'national highways'],
];
// What the map here does that Google My Maps (5 MB, 2,000 rows) can't: every layer in full (owner, 2026-12-11,
// after a 58 MB KML failed there). The counts come from the catalog, so the line stays true after a refresh.
const rowsOf = (id) => catalog.layers.find((l) => l.id === id)?.rows;
const fullLayersHtml = (() => {
  const wild = rowsOf('gs_wildlife'), hosp = rowsOf('nhp_hospitals');
  if (!wild || !hosp) throw new Error('FULL_LAYERS: gs_wildlife or nhp_hospitals has no rows in the catalog');
  return 'Google My Maps officially opens files of up to 5 MB and 2,000 rows. ' +
    `<strong>View map on bharatlas has no such limit:</strong> all <a data-full-ex href="/view/gs_wildlife">${fmtInt(wild)} wildlife areas</a>, ` +
    `all <a data-full-ex href="/view/nhp_hospitals">${fmtInt(hosp)} hospitals</a> and every ward open in full, with every field. ` +
    'Filter one down in View map to take a part to My Maps.';
})();
// The home page says the same as a block under the "Try:" pills (owner, 2026-12-11: "not just a lot of
// text"): My Maps' limit, then the maps here with two examples (rotated, below), then what to do for My Maps.
const fullLayersBlockHtml = (() => {
  const wild = rowsOf('gs_wildlife'), hosp = rowsOf('nhp_hospitals');
  return '<dl class="limits__rows">' +
    '<div class="limits__row"><dt>Google My Maps</dt><dd>Up to 5 MB and 2,000 rows a file</dd></div>' +
    '<div class="limits__row limits__row--here"><dt>View map on bharatlas</dt><dd><strong>No limit.</strong> ' +
    `All <a data-full-ex href="/view/gs_wildlife">${fmtInt(wild)} wildlife areas</a>, ` +
    `all <a data-full-ex href="/view/nhp_hospitals">${fmtInt(hosp)} hospitals</a> and every ward, with every field</dd></div>` +
    '</dl><p class="limits__note">Need it in My Maps? Filter it in View map and download that part.</p>';
})();
// The examples the home page picks two from on each visit (home-hero.ts rotateFullExamples), like the
// "Try:" pills: every viewable curated layer too big for My Maps, in its own unit ("665 protected areas").
// Only units that read well in "all 665 protected areas" (not "7,795 polygons" or "36 states & UTs");
// wards stay out, as the line already says "every ward".
const MY_MAPS_BYTES = 5 * 1024 * 1024;
const FULL_EXAMPLE_UNITS = new Set(['protected areas', 'hospitals', 'schools', 'villages', 'gram panchayats', 'wetlands',
  'dams', 'reservoirs', 'lakes', 'ponds', 'waterbodies', 'earthquake events', 'landslides', 'bus stops', 'monuments',
  'places', 'habitations', 'health facilities', 'assembly constituencies', 'police stations']);
const fullExamplesPool = (() => {
  const seen = new Set();
  return catalog.layers.flatMap((l) => {
    const unit = LEVEL_META[l.level]?.unit || '';
    const big = (l.kml?.bytes ?? 0) > MY_MAPS_BYTES || (l.rows ?? 0) > 2000;
    const viewable = !!(l.pmtiles?.url || l.geojson?.url);
    if (!big || !viewable || l.provenance === 'community' || !l.rows || !FULL_EXAMPLE_UNITS.has(unit) || seen.has(unit)) return [];
    seen.add(unit);
    return [{ href: `/view/${l.id}`, text: `${fmtInt(l.rows)} ${unit}` }];
  });
})();
const fullLayersPoolAttr = esc(JSON.stringify(fullExamplesPool));

// The FAQ's list of sources, from the layers themselves (owner, 2026-12-11: the hand-kept lists had
// drifted, 27 sources missing). Per theme, in the themes' order: each source a layer credits, once, linked.
const sourcesByThemeHtml = (() => {
  const byCat = new Map();
  for (const l of catalog.layers) {
    const p = l.attribution?.primary;
    if (!p?.name) continue;
    const cat = catOf(l.category);
    if (!byCat.has(cat)) byCat.set(cat, new Map());
    byCat.get(cat).set(p.name, p.url || '');
  }
  return [...Object.keys(catalog.categories || {}), 'other'].filter((c) => byCat.has(c)).map((c) => {
    const label = catalog.categories?.[c] || 'Other'; // catalog.categories: id -> its label
    const names = [...byCat.get(c)].sort(([a], [b]) => a.localeCompare(b))
      .map(([n, u]) => (u ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(n)}</a>` : esc(n)));
    return `<p><strong>${esc(label)}.</strong> ${names.join(' · ')}</p>`;
  }).join('\n');
})();

const quickSearchHtml = `<nav class="quick-search" aria-label="Try a search"><span class="quick-search__label">Try:</span>${QUICK_SEARCHES
  .map(([label, q]) => `<a href="/?q=${encodeURIComponent(q).replace(/%20/g, '+')}" data-q="${esc(q)}">${esc(label)}</a>`)
  .join('')}</nav>`;

// "updated <date>": the newest layer fetch in the catalogue.
const newestFetch = catalog.layers.map((l) => l.fetched_at || '').sort().pop()?.slice(0, 10) || '';
const updatedHtml = newestFetch
  ? `<time datetime="${newestFetch}">${fmtDate(newestFetch)}</time>`
  : '';

const VISIBLE_LIMIT = 6;

// One theme's layers within one realm: curated levels (LEVEL_ORDER) and community cards.
const sectionContent = (realm, cat) => {
  // A level holding a requested layer opens its section, so it is never folded under "Show all".
  const levelsInCat = requestedFirst(
    LEVEL_ORDER.filter((lvl) => byLevel[lvl]?.length && categoryByLevel[lvl] === cat && realmByLevel[lvl] === realm),
    byLevel,
  );
  const commInCat = (communityByCategory[cat] || []).filter((s) => realmOf({ id: s.id, category: cat }) === realm);
  return { levelsInCat, commInCat, total: levelsInCat.reduce((n, lvl) => n + byLevel[lvl].length, 0) + commInCat.length };
};

// A theme's section within a realm, id "<realm>-<theme>". The theme's largest
// section also carries the plain theme id on its heading, so /layers#water
// (home theme cards, the sitemap, old links) still lands.
function renderCategorySection(realm, cat, { levelsInCat, commInCat, total }, plainId) {
  const catLabel = (catalog.categories || {})[cat] || cat;
  const overflows = levelsInCat.length + commInCat.length > VISIBLE_LIMIT;

  // Tag rows beyond VISIBLE_LIMIT with `row--collapsed`; main.ts toggles
  // the section's `.expanded` state to reveal them. Search + category-pill
  // filters bypass this (visible regardless of overflow state).
  const rowsHtml = levelsInCat
    .map((lvl, i) => renderRow(lvl, byLevel[lvl], { collapsed: overflows && i >= VISIBLE_LIMIT }))
    .join('\n');
  const commHtml = commInCat
    .map((s, i) => renderCommunityCard(s, { collapsed: overflows && (levelsInCat.length + i) >= VISIBLE_LIMIT }))
    .join('\n');

  const showMore = overflows
    ? `<button type="button" class="show-more" data-show-more aria-expanded="false">Show all ${total} ${esc(catLabel.toLowerCase())} layers</button>`
    : '';

  const html = `<section class="category-section" id="${realm}-${esc(cat)}" data-category="${esc(cat)}">
      <header class="category-section__head">
        <h3 class="category-section__title"${plainId ? ` id="${esc(cat)}"` : ''}>${esc(catLabel)}</h3>
        <span class="category-section__count">${total} layer${total === 1 ? '' : 's'}</span>
      </header>
      <div class="category-section__body">
        ${rowsHtml}
        ${commHtml}
        ${showMore}
      </div>
      <a href="/preview?category=${esc(cat)}" class="category-cta">Add a map to ${esc(catLabel)}</a>
    </section>`;
  return { html, total, label: catLabel };
}

const allCategories = new Set([
  ...Object.values(categoryByLevel),
  ...Object.keys(communityByCategory),
]);
const sortedCats = [...new Set([...CATEGORY_ORDER, 'other'])].filter((c) => allCategories.has(c));

// /layers (Option B, then realms): three realms (shared/realms.json), each
// with a section per theme that has layers there, and an index beside them
// grouped the same way. Rendered in page order: renderRow fills the search
// index (/layer-index.json) as it goes, and it must follow the rows.
const planned = REALMS.map((realm) => ({
  realm,
  parts: sortedCats.map((cat) => ({ cat, realm: realm.id, c: sectionContent(realm.id, cat) })).filter(({ c }) => c.total),
}));
// Each theme's largest section (the first on a tie) takes the plain anchor.
const largest = new Map();
for (const { parts } of planned) {
  for (const p of parts) if (!largest.has(p.cat) || p.c.total > largest.get(p.cat).c.total) largest.set(p.cat, p);
}
const realmBlocks = planned
  .filter(({ parts }) => parts.length)
  .map(({ realm, parts }) => {
    const sections = parts.map((p) => ({ cat: p.cat, ...renderCategorySection(realm.id, p.cat, p.c, largest.get(p.cat) === p) }));
    return { ...realm, sections, total: sections.reduce((n, s) => n + s.total, 0) };
  });

// In the air: the live sky over a place is mugilu's job, not a layer.
const MUGILU = 'For live air quality, heat, rain and weather warnings over any place in India, see';
const MUGILU_HREF = 'https://mugilu.live';
const MUGILU_CARD = `<aside class="sister-card" aria-label="Sister site">
        <p>${MUGILU} mugilu, our sister site.</p>
        <a class="btn btn--line" href="${MUGILU_HREF}" target="_blank" rel="noopener">Open mugilu</a>
      </aside>`;

const categorySections = realmBlocks
  .map((r) => `<section class="realm" id="${r.id}" aria-labelledby="${r.id}-title">
      <header class="realm__head">
        <h2 class="realm__title" id="${r.id}-title">${esc(r.name)}</h2>
        <p class="realm__desc">${esc(r.desc)}</p>
      </header>
      ${r.sections.map((s) => s.html).join('\n')}
      ${r.id === 'air' ? MUGILU_CARD : ''}
    </section>`)
  .join('\n');

const indexLink = (href, inner, n, cls = '') =>
  `<a${cls ? ` class="${cls}"` : ''} href="#${href}">${inner}<span class="theme-index__n">${n}</span></a>`;
const themeIndexHtml = realmBlocks
  .map((r) => `<div class="theme-index__group">${indexLink(r.id, `<span>${esc(r.name)}</span>`, r.total, 'theme-index__realm')}${r.sections
    .map((s) => indexLink(`${r.id}-${esc(s.cat)}`, `${legendGlyph(s.cat)}<span>${esc(s.label)}</span>`, s.total))
    .join('')}</div>`)
  .join('');
const sectionCats = [...largest.keys()];

// Home "Browse by theme": the same realms and sections as /layers, a card per
// section (no "All layers" card: the "See all N layers" button does that).
// Community layers sit on the ground by default, so their card (/layers
// filtered to them) joins that realm. A theme in two realms describes itself
// once: on its card in the theme's own realm (realms.json default), where the
// line fits, else on its largest card.
const placed = new Set(realmBlocks.flatMap((r) => r.sections.map((s) => `${r.id}-${s.cat}`)));
const describedIn = (cat) => {
  const home = realmOf({ category: cat });
  return placed.has(`${home}-${cat}`) ? home : largest.get(cat).realm;
};
const homeRealmsHtml = realmBlocks
  .map((r) => {
    const cards = r.sections.map((s) => themeCard(s.cat, s.label, s.total, `/layers#${r.id}-${s.cat}`, describedIn(s.cat) === r.id));
    if (r.id === 'ground' && community.length) cards.push(themeCard('community', 'Community', community.length, '/layers?q=community'));
    const note = r.id === 'air'
      ? `<p class="realm-group__note">${MUGILU} <a href="${MUGILU_HREF}" target="_blank" rel="noopener">mugilu</a>, our sister site.</p>`
      : '';
    return `<div class="realm-group">
        <h3 class="realm-group__title"><a href="/layers#${r.id}">${esc(r.name)}</a></h3>
        <p class="realm-group__desc">${esc(r.desc)}</p>
        <nav class="theme-grid" aria-label="${esc(r.name)} themes">${cards.join('')}</nav>${note}
      </div>`;
  })
  .join('\n');

const tmpl = await readFile(resolve(WEB, 'index.template.html'), 'utf8');
const homeDownloads = dlCounts.total;
// API/MCP totals for the home line and the /layers block (shown once past API_SHOW_MIN).
const apiUse = (await fetchUsageTotals()) ?? { api: 0, mcp: 0 };
const siteUse = { downloads: homeDownloads, ...apiUse };
// Turnstile site key: the test key locally and on pull requests; a deploy build without the real one fails here.
// The map's problem report (layer-feedback.ts), /preview and the /take-part form use it.
const TURNSTILE_SITEKEY = turnstileSiteKey(process.env);
const out = fillTemplate(tmpl, {
  TURNSTILE_SITEKEY,
  REALM_GROUPS: homeRealmsHtml,
  SEO_HEAD: homeSeo,
  HEAD_ICONS,
  TOKENS: MAP_TOKENS,
  NAV: renderNav('home'),
  FOOTER,
  DROP_OVERLAY: DROP_OVERLAY_CSS,
  POPULAR: popularHtml,
  MAP_BRAND: `<a class="map-brand" href="/" aria-label="bharatlas home">${brandMarkSvg(26)}</a>`,
  QUICK_SEARCH: quickSearchHtml,
  FULL_LAYERS_BLOCK: fullLayersBlockHtml,
  FULL_LAYERS_POOL: fullLayersPoolAttr,
  INDIA_MAP: indiaMapHtml({ wardBboxes: WARD_BBOXES, catalog, cityCount: WARD_CITY_COUNT }),
  LAYER_TOTAL: String(totalLayers),
  UPDATED: updatedHtml,
  DOWNLOAD_TOTAL: homeDownloads > 0 ? ` · <span class="search-meta__count">${fmtCount(homeDownloads)}</span> downloads` : '',
  // Its own slot: the live refresh (live-counts.ts) rewrites #dl-total only.
  API_TOTAL: homeUsageSuffix(apiUse),
});

await writeFile(resolve(WEB, 'index.html'), await minifyInlineStyles(out));

const LAYERS_TRAIL = [['All layers', '/layers']];
const layersSeo = seoHead({
  title: 'All layers',
  description: `All ${totalLayers} of India's open map layers by theme: boundaries, city wards, water, environment and more. View any of them on a map or download it.`,
  url: ORIGIN + '/layers',
  structuredData: { '@context': 'https://schema.org', ...crumbs(...LAYERS_TRAIL) },
});
const layersTmpl = await readFile(resolve(WEB, 'layers.template.html'), 'utf8');
// Source indentation is about 1 KB gzipped on /layers (its 50 KB budget). A
// run of whitespace renders as one space, and the page has no <pre> or
// <textarea>, so dropping the indent after each newline changes nothing seen.
const dropIndent = (html) => html.replace(/\n\s+/g, '\n');
await writeFile(
  resolve(WEB, 'layers.html'),
  dropIndent(await minifyInlineStyles(fillTemplate(layersTmpl, {
    SEO_HEAD: layersSeo,
    HEAD_ICONS,
    TOKENS,
    NAV: renderNav('layers', { trail: LAYERS_TRAIL }),
    FOOTER,
    THEME_INDEX: themeIndexHtml,
    CATEGORY_SECTIONS: categorySections,
    LAYER_TOTAL: String(totalLayers),
    THEME_TOTAL: String(sectionCats.length),
    USAGE_BLOCK: usageBlockHtml(siteUse),
  }))),
);
await writeFile(resolve(WEB, 'public', 'layer-index.json'), JSON.stringify(layerIndex));
// Ward names for the home search (src/ward-names.ts): one map per city (ward-places order: current first),
// from the ward-index sidecars.
const WARD_INDEX = resolve(WEB, 'public', 'ward-index');
const wardSidecars = existsSync(WARD_INDEX)
  ? readdirSync(WARD_INDEX).filter((f) => f.endsWith('.json')).sort()
    .map((f) => JSON.parse(readFileSync(resolve(WARD_INDEX, f), 'utf8')))
  : [];
const wardNames = buildWardNames(wardSidecars, [...Object.keys(WARD_PLACES), ...wardSidecars.map((s) => s.id)],
  Object.fromEntries(Object.entries(WARD_PLACES).map(([id, p]) => [id, p.city])),
  Object.fromEntries([...curatedById.values()].map((l) => [l.id, LEVEL_META[l.level]?.label || l.id])));
await writeFile(resolve(WEB, 'public', 'ward-names.json'), JSON.stringify(wardNames));
// Towns of the ward maps that hold many towns, for the home search (src/town-names.ts), each with the city
// ward map that covers it, if any; their wards and localities by name (/ward-search/<shard>.json) and their
// wards by town (/town-wards/<id>.json, src/town-wards.ts). Rebuilt whole, so a town or shard that went leaves
// no file.
const TOWN_WARDS = JSON.parse(readFileSync(resolve(ROOT, 'shared', 'town_wards.json'), 'utf8'));
const TOWN_LOCALITIES = JSON.parse(readFileSync(resolve(ROOT, 'shared', 'town_localities.json'), 'utf8'));
const layerRows = Object.fromEntries([...curatedById.values()].map((l) => [l.id, l.rows]));
const townIndexBase = buildTownIndex(TOWN_INDEX, WARD_PLACES, WARD_BBOXES, layerRows);
const wardShards = buildWardShards(TOWN_WARDS, townIndexBase, TOWN_LOCALITIES);
await writeFile(resolve(WEB, 'public', 'town-index.json'), JSON.stringify({ ...townIndexBase, shards: Object.keys(wardShards).sort() }));
for (const [dir, files] of [['ward-search', wardShards], ['town-wards', TOWN_WARDS.towns]]) {
  await rm(resolve(WEB, 'public', dir), { recursive: true, force: true });
  await mkdir(resolve(WEB, 'public', dir), { recursive: true });
  for (const [name, body] of Object.entries(files)) await writeFile(resolve(WEB, 'public', dir, `${name}.json`), JSON.stringify(body));
}
// Each row's downloads, fetched when the row opens; rebuilt whole so a retired row leaves no file.
const LAYER_DL = resolve(WEB, 'public', 'layer-dl');
await rm(LAYER_DL, { recursive: true, force: true });
await mkdir(LAYER_DL);
await Promise.all([...rowDownloads].map(([row, dl]) => writeFile(resolve(LAYER_DL, `${row}.json`), JSON.stringify(dl))));
console.log(`prerendered /layers: ${sectionCats.length} themes, ${layerIndex.length} rows in the search index, ` +
  `${wardNames.wards.length} ward names from ${wardNames.layers.length} cities`);
console.log(`prerendered home: ${sortedCats.length} categories, ${LEVEL_ORDER.filter((l) => byLevel[l]?.length).length} curated levels, ${community.length} community`);

// Helper: prerender a page that just needs an SEO head.
async function renderPage(name, seoOpts, extra = {}, navKey = name) {
  const path = resolve(WEB, `${name}.template.html`);
  if (!existsSync(path)) return;
  const tmpl = gatePointProfiles(await readFile(path, 'utf8'), POINT_PROFILES);
  const out = fillTemplate(tmpl, {
    SEO_HEAD: seoHead(seoOpts),
    HEAD_ICONS,
    TOKENS,
    // The trail under the header is the one the page's JSON-LD declares.
    NAV: renderNav(navKey, { trail: trailOf(seoOpts.structuredData) }),
    FOOTER,
    ...extra,
  });
  await writeFile(resolve(WEB, `${name}.html`), await minifyInlineStyles(out));
  console.log(`prerendered /${name}`);
}

// FAQ answers written as HTML are shown as written; their FAQPage JSON-LD carries
// the same words as plain text (Google wants the markup to match the page).
function htmlToText(html) {
  return unescapeHtml(html
    .replace(/<\/?(p|br)\b[^>]*>/gi, ' ')
    .replace(/<[^>]+>/g, ''))
    .replace(/\s+/g, ' ')
    .trim();
}
const faqPage = (items) => ({
  '@type': 'FAQPage',
  mainEntity: items.map(({ q, text }) => ({
    '@type': 'Question',
    name: q,
    acceptedAnswer: { '@type': 'Answer', text },
  })),
});

// /about FAQ: the visible <dl class="faq wide"> and its FAQPage JSON-LD, from this one
// list (the wording the owner approved on 2026-11-17). `q` and `a` are HTML as shown;
// `id` is an anchor on the question.
const ABOUT_FAQ = [
  {
    q: `Do I need to sign up?`,
    a: `No. Viewing, searching, downloading, asking and adding a map all work without an account. When you publish a layer you receive a one-time admin token (also downloadable as a <code>.txt</code> backup) to keep: it proves you made it. To change or remove that submission, <a href="/terms#contact">contact us</a> with the token.`,
  },
  {
    q: `What data sources does bharatlas use?`,
    a: `
        <p>Each layer names its source and links to it on its map page. Every source a layer credits today, by theme:</p>
${sourcesByThemeHtml}
        <p>Community layers credit their own source.</p>
      `,
  },
  {
    q: `Why won't some KML files open in Google My Maps?`,
    a: `Google My Maps opens a KML of up to 5 MB and 2,000 rows, and a KMZ counts the KML inside it. Many layers are bigger: the wildlife areas KML is ${fmtBytes(catalog.layers.find((l) => l.id === 'gs_wildlife')?.kml?.bytes)}, and the hospitals layer has ${fmtInt(rowsOf('nhp_hospitals'))} rows. When a KML is over either limit, bharatlas asks before downloading it. To take part of a layer to My Maps, filter it in View map (one state, say) and download that. View map on bharatlas shows the whole layer.`,
  },
  {
    q: `What licences apply?`,
    a: `${OPEN_DATA_NOTE.replace(/\.$/, '')}: they are marked <strong>Non-commercial only</strong> on the layer, on its map page and in every API and MCP answer. Each layer names its own licence. Community layers choose from an open-licence list: CC0, CC-BY, CC-BY-SA, ODbL, ODC-PDDL, GODL-India or CDLA Permissive 2.0. Proprietary or "all rights reserved" content is refused.`,
  },
  {
    q: `How do you choose sources?`,
    id: 'sources-and-licensing',
    a: `
        <p>Curated layers come from Indian government bodies (central, state and city), public institutions, open-data communities such as DataMeet and OpenCity, and openly licensed research and industry datasets. We favour data you can't get from a map app: official boundaries and jurisdictions, regulatory zones, and measured or surveyed records.</p>
        <p><strong>Government data.</strong> Publicly funded geospatial data is meant to be freely available (National Geospatial Guidelines 2021, National Geospatial Policy 2022). We republish it with full credit to the publishing department, including where a portal's general website terms ask visitors to seek permission. A few layers carry a non-commercial licence: they are marked <strong>Non-commercial only</strong> on their card, on their map page and in every API and MCP answer, so check before using them in a product or for a client. We leave out privately owned data without an open licence, and personal data.</p>
        <p><strong>Licence labels.</strong> Where the publisher states an open licence (for example GODL-India or CC BY), the layer carries it. Data taken straight from a government source that states no licence (such as LGD, NIC or a State Election Commission) carries CC-BY-4.0, with credit to that source. A copy taken from an open-data republisher keeps the republisher's licence (for example CC0 from ramSeraph's indianopenmaps), and the card and notes credit both. Derived layers, which bharatlas builds from named sources, state their licence and say how they were made in their notes.</p>
${POINT_PROFILES ? POINT_PROFILE_CREDITS : ''}
        <p><strong>Changes and removal.</strong> If you publish a dataset shown here and want it corrected, credited differently or removed, email <a href="mailto:sathya@urbanmorph.com">sathya@urbanmorph.com</a> or open a <a href="https://github.com/urbanmorph/geodata/issues">GitHub issue</a>. We act on publisher requests promptly.</p>
      `,
  },
  {
    q: `Is my file uploaded when I drop it?`,
    a: `No, not until you click <strong>Publish</strong>. Parsing, validation and the map render all happen in your browser. Only Publish sends the file to bharatlas, where it waits for a maintainer to review it.`,
  },
  {
    q: `What's the difference between adding a map and collect?`,
    a: `Adding a map (<a href="/preview">/preview</a>) is for data you already have as one complete file: check it, then publish it. <a href="https://collect.bharatlas.com">collect</a> is for data you don't have yet: make a form, many people add points from the field over time, then you review and publish the result. One publishes; the other gathers.`,
  },
  {
    q: `How can I trust community layers?`,
    a: `Each carries a source URL, attribution and an open licence on the layer and its map page. Automated checks validate licence, attribution and basic geometry, then a curator reviews each submission before it appears; neither step verifies accuracy beyond the contributor's self-attestation. Every layer also has <strong>Useful</strong> and <strong>Report a problem</strong>, so others can say what they found. For sensitive use, follow the source link to confirm provenance.`,
  },
  {
    q: `Can AI assistants read and recommend bharatlas?`,
    a: `Yes. The hosted MCP server at <code>https://bharatlas.com/mcp</code> lets an assistant query every layer directly. The robots.txt allows GPTBot, ClaudeBot, PerplexityBot, Google-Extended and other major AI crawlers, and every layer's map page and every <code>/c/&lt;id&gt;</code> view page is server-rendered as plain HTML with JSON-LD <code>Dataset</code> structured data.`,
  },
];
// /about's counts and licence list, from the same figures /layers and /docs print.
const ABOUT_REALM_TEXT = {
  below: 'Geology and rock types, active faults and past earthquakes, minerals and coal blocks, aquifers, groundwater levels and quality, land subsidence in big cities, tunnels and buried utilities.',
  ground: 'Every admin level from state to village, Fifth and Sixth Schedule Areas, constituencies, pincodes, municipal wards, forests and wildlife areas, rivers, wetlands and dams, floods and landslides, highways, railways, metro, bus and ferry stops, hospitals, schools, power plants, and scheme lists mapped to districts and villages.',
  air: 'The tracks of past cyclones. For live air quality, heat and rain over any place, see <a href="https://mugilu.live" target="_blank" rel="noopener">mugilu</a>, our sister site.',
};
const aboutRealmsHtml = realmBlocks
  .map((r) => `      <li><span class="k">${esc(r.name)} (${r.total})</span> <span>${ABOUT_REALM_TEXT[r.id] ?? esc(r.desc)}</span></li>`)
  .join('\n');
const ncLayers = catalog.layers.filter(layerIsNonCommercial);
const ncLicences = [...new Set(ncLayers.map((l) => l.licence).filter(Boolean))];
const aboutLicences = docsStats(catalog, 0, community).licences.map(([lic, n]) => `${esc(lic)} (${n})`).join(', ');
const aboutNc = ncLayers.length
  ? `The ${plural(ncLayers.length, 'layer')} under ${ncLicences.map(esc).join(', ')}${ncLicences.includes('NRSC terms') ? ' (data from ISRO\'s National Remote Sensing Centre, through Bhuvan and NDEM)' : ''} ${ncLayers.length === 1 ? 'is' : 'are'} for non-commercial use only, marked <strong>${NC_LABEL}</strong> wherever they appear.`
  : '';
const aboutFaqHtml = `<dl class="faq wide">\n${ABOUT_FAQ.map(({ q, a, id }) =>
  `      <dt${id ? ` id="${id}"` : ''}>${q}</dt>\n      <dd>${a}</dd>\n`).join('\n')}    </dl>`;

await renderPage('about', {
  title: 'About',
  description:
    `India's open atlas: ${totalLayers} map layers, from rocks and aquifers to wards and cyclone tracks. View, search, ask by API or MCP, or download. Free, no sign-up.`,
  url: ORIGIN + '/about',
  image: ogImage('og-about'),
  structuredData: {
    '@context': 'https://schema.org',
    '@graph': [
      crumbs(['About', '/about']),
      {
        '@type': 'AboutPage',
        name: 'About bharatlas',
        url: ORIGIN + '/about',
        author: { '@id': ORIGIN + '/about#sathya' },
        publisher: PUBLISHER_LD,
      },
      {
        '@type': 'Person',
        '@id': ORIGIN + '/about#sathya',
        name: 'Sathya Sankaran',
        url: 'https://www.sathyasankaran.com',
        sameAs: [
          'https://linkedin.com/in/sathyasankaran',
          'https://github.com/urbanmorph',
        ],
        worksFor: { '@type': 'Organization', name: 'Urban Morph', url: 'https://urbanmorph.com' },
      },
      faqPage(ABOUT_FAQ.map(({ q, a }) => ({ q: htmlToText(q), text: htmlToText(a) }))),
    ],
  },
}, {
  ABOUT_FAQ: aboutFaqHtml,
  ABOUT_LAYERS: String(totalLayers),
  ABOUT_THEMES: String(sectionCats.length),
  ABOUT_REALMS: aboutRealmsHtml,
  ABOUT_COMMUNITY: community.length ? ` It includes ${plural(community.length, 'layer')} added by the community and approved by a curator.` : '',
  ABOUT_WARD_CITIES: String(WARD_CITY_COUNT),
  FULL_LAYERS: fullLayersHtml,
  ABOUT_LICENCES: aboutLicences,
  ABOUT_NC: aboutNc,
  ABOUT_UPDATED: updatedHtml || 'not dated',
});

await renderPage(
  'preview',
  {
    title: 'Add a map, or view and verify a geo file',
    description:
      "Drop a GeoJSON, KML, KMZ or Parquet file to see it on a map and validate it in your browser. Optionally publish to bharatlas under an open licence.",
    url: ORIGIN + '/preview',
    image: ogImage('og-preview'),
    structuredData: {
      '@context': 'https://schema.org',
      '@graph': [
        crumbs(['Take part', '/take-part'], ['Add a map', '/preview']),
        {
          '@type': 'WebApplication',
          name: 'bharatlas · preview',
          url: ORIGIN + '/preview',
          applicationCategory: 'UtilityApplication',
          operatingSystem: 'Web',
        },
      ],
    },
  },
  {
    TURNSTILE_SITEKEY, TOKENS: MAP_TOKENS,
    THEME_OPTIONS: themeOptionsHtml(THEMES), LICENCE_OPTIONS: licenceOptionsHtml(OPEN_LICENCES),
  },
);

// Shared minimal WebSite ref for isPartOf (legal pages, /take-part).
const WEBSITE_REF = { '@type': 'WebSite', name: 'bharatlas', url: ORIGIN + '/' };

// /take-part: every way to take part. Add a map hands a file to /preview; request, support and grants
// share the one form (src/request-layer.ts) that posts to /api/request-layer.
await renderPage('take-part', {
  title: 'Take part',
  description:
    "Add a map you have, request a layer you need (free), support the layers you rely on, or fund a sector's layers. Everything on bharatlas stays open to everyone.",
  url: ORIGIN + '/take-part',
  structuredData: {
    '@context': 'https://schema.org',
    '@graph': [
      crumbs(['Take part', '/take-part']),
      { '@type': 'WebPage', name: 'Take part', url: ORIGIN + '/take-part', isPartOf: WEBSITE_REF },
    ],
  },
}, { TURNSTILE_SITEKEY, DROP_OVERLAY: DROP_OVERLAY_CSS });

await renderPage('privacy', {
  title: 'Privacy',
  description:
    "Bharatlas runs without accounts, ad-tech or tracking cookies (only cookieless, aggregate traffic counts). This page explains what we store (very little) and what we don't.",
  url: ORIGIN + '/privacy',
  structuredData: {
    '@context': 'https://schema.org',
    '@graph': [
      crumbs(['Privacy', '/privacy']),
      {
        '@type': 'WebPage',
        name: 'Privacy',
        url: ORIGIN + '/privacy',
        isPartOf: WEBSITE_REF,
        about: 'Privacy practices for bharatlas: no accounts, no ad-tech, no tracking cookies, cookieless aggregate analytics only.',
      },
    ],
  },
});

await renderPage('terms', {
  title: 'Terms',
  description:
    "Terms for using bharatlas: open data credited to its source (a few layers non-commercial only), no warranty of accuracy, contributor attests right to share. Short and plain-English.",
  url: ORIGIN + '/terms',
  structuredData: {
    '@context': 'https://schema.org',
    '@graph': [
      crumbs(['Terms', '/terms']),
      {
        '@type': 'WebPage',
        name: 'Terms',
        url: ORIGIN + '/terms',
        isPartOf: WEBSITE_REF,
        about: 'Terms of use for bharatlas: open data credited to its source (a few layers non-commercial only), no warranty of accuracy, contributor attests right to share.',
      },
    ],
  },
});

// /design: the living style guide, built from shared/tokens.mjs (scripts/design-page.mjs).
await renderPage('design', {
  title: 'Design',
  description: 'How bharatlas looks and reads: colours, type, spacing, buttons, accessibility and word rules, shown with the real values the site uses.',
  url: ORIGIN + '/design',
  structuredData: { '@context': 'https://schema.org', ...crumbs(['Design', '/design']) },
}, { DESIGN_BODY: designPageBody() });

// /docs FAQ — mirrors the visible "Common questions" section emitted into
// docs.template.html. Targets queries an LLM (or a human) is likely to ask
// before reading the full reference. Keep answers tight and curl-shaped so
// they're directly copy-pastable.
const DOCS_FAQ = [
  {
    q: 'Do I need an API key to use the bharatlas API?',
    a: 'No. The API is public, read-only and CORS-enabled. No auth, no signup, no API key. Rate limit is 120 requests per minute per IP, 60/min for the locate endpoints. Please send a `User-Agent` that names your app (for example `my-app/1.0`). We read it only to tell apps, AI tools and crawlers apart, so our counts of how each mode is used stay honest. We don\'t store it, and we don\'t track who you are. The full description is at https://bharatlas.com/api/v1/openapi.json (OpenAPI 3.1).',
  },
  {
    q: 'How do I list all geo layers via the API?',
    a: 'GET https://bharatlas.com/api/v1/layers returns every curated layer with pagination. Optional filters: ?category=, ?level=, ?source=, ?q= for full-text search.',
  },
  {
    q: 'How do I find what state or district a coordinate is in?',
    a: `GET https://bharatlas.com/api/v1/locate?lat=12.97&lng=77.59 runs point-in-polygon across ${LOCATE_N} admin and zone layers (plus the city ward layer covering the point) in a single call. Returns state, district, ward, pincode, seismic zone, eco-zone and more, with LGD codes to join on.`,
  },
  {
    q: 'How do I find features near a point?',
    a: 'GET https://bharatlas.com/api/v1/nearby?lat=12.97&lng=77.59&layer=wris_reservoirs&radius_km=50 finds features from any layer within a radius. Works for points, polygons and lines: points are measured to the point, lines and polygons to the nearest part of their shape (0 inside a polygon).',
  },
  ...(POINT_PROFILES ? POINT_PROFILE_FAQ : []),
  {
    q: 'How do I query a layer with column filters?',
    a: 'GET https://bharatlas.com/api/v1/layers/:id/query?where=col=val&select=col1,col2&group_by=col. Reads parquet directly from R2 at runtime. Call /schema first to discover column names.',
  },
  {
    q: 'What download formats does bharatlas support?',
    a: 'Up to 5 formats per layer: parquet (DuckDB, Pandas, R, Spark), pmtiles (web maps), geojson (QGIS, D3), kml (Google Earth) and shapefile (ArcGIS). Use /api/v1/layers/:id to get direct download URLs.',
  },
  {
    q: 'How do I connect an LLM to the bharatlas API?',
    a: 'Use the bharatlas MCP server. The hosted server, https://bharatlas.com/mcp (Streamable HTTP, no key), is in Claude\'s connector directory; install bharatlas from ChatGPT\'s plugin directory (https://chatgpt.com/plugins/plugin_asdk_app_6b17fb176e588191a90a82f0d3799393); in any other MCP client, add the URL as a custom connector (no key); in Claude Code, install the plugin (/plugin marketplace add urbanmorph/geodata, then /plugin install bharatlas@bharatlas). For collect authoring too, add the npm package (npx -y bharatlas-mcp@latest) to any MCP client. It works with any MCP-capable assistant: schema-first querying, spatial joins and, with a collect share link, authoring your own maps.',
  },
  {
    q: 'How do I collect map data from the field with a shared form?',
    a: 'Use collect (collect.bharatlas.com), the write side. Design a small form, share a link, and anyone who has it adds points from their phone with no account. You review incoming points, then publish the approved ones to bharatlas, where a curator approves the submission before it appears. API base: https://collect.bharatlas.com/api/collect/v1.',
  },
  {
    q: 'How do I manage or publish a collect map from an LLM?',
    a: 'Create the map online at collect.bharatlas.com (no account, no key), then use the bharatlas MCP (npx bharatlas-mcp@latest): register_map with a share link. The link scope sets what you can do: view reads and exports published points, collect adds in the browser, admin can edit, moderate, import and publish. The link is the credential, so no API key is needed for maps you made online.',
  },
  {
    q: 'How do I create a collect map programmatically?',
    a: 'POST https://collect.bharatlas.com/api/collect/v1/collections with an X-API-Key header (the anti-abuse gate; the browser flow uses Turnstile instead). It returns admin, collect and view links whose tokens live in the URL fragment. Then GET /collections/:id/records to review and POST /collections/:id/publish to submit approved points to bharatlas for review (a maintainer approves before it appears). Or from an LLM: the bharatlas MCP (npx bharatlas-mcp@latest) authors collect maps too, register your share link with register_map then moderate and publish.',
  },
  {
    q: 'Where do published collect maps show up?',
    a: 'As community submissions, once a curator approves them. GET https://bharatlas.com/api/v1/submissions lists approved submissions, and the read MCP tool list_submissions surfaces them to an LLM. An approved collect map is queryable via /api/v1/layers/:id/query like any other layer.',
  },
];

const docs = docsStats(catalog, dlCounts.total, community);
// Plain-text answers: escaped on the page so "&select=" reads as typed (not "§lect").
const docsFaqHtml = `      <h2>Common questions</h2>\n${DOCS_FAQ.map(({ q, a }) => `      <h3>${esc(q)}</h3>\n      <p>${esc(a)}</p>`).join('\n')}\n`;

await renderPage('docs', {
  title: 'API v1',
  description:
    "Public JSON API for India's open geo layers. List, query and filter layers, locate a point across every admin and zone layer, find features nearby, download in open formats. No auth, no API key.",
  url: ORIGIN + '/docs',
  structuredData: {
    '@context': 'https://schema.org',
    '@graph': [
      crumbs(['API docs', '/docs']),
      {
        '@type': 'WebAPI',
        name: 'bharatlas API v1',
        description: `Public JSON API for India's open geo layers. ${Object.keys(openapiFor(POINT_PROFILES).paths).length} endpoints: locate a point, find features nearby,${POINT_PROFILES ? ' say what is below and on the ground at a point,' : ''} list layers, read a layer's schema, query, filter, group and export its rows, usage and download counts, themes, levels, community submissions and dated releases.`,
        url: ORIGIN + '/docs',
        provider: PUBLISHER_LD,
        documentation: ORIGIN + '/docs',
      },
      faqPage(DOCS_FAQ.map(({ q, a }) => ({ q, text: a }))),
    ],
  },
}, {
  DOCS_FAQ_HTML: docsFaqHtml,
  DOCS_LAYERS: String(docs.layers),
  DOCS_LOCATE_N: String(LOCATE_N),
  DOCS_DOWNLOADS: docs.downloads > 0 ? `<span id="docs-dl-total">${fmtCount(docs.downloads)}</span> downloads so far.` : '',
  DOCS_LICENCES: docs.licences
    .map(([lic, n]) => `<li><b>${n}</b>${esc(lic)}</li>`)
    .join(''),
});

// /mcp "What you can ask": the visible questions (under their group headings) and the
// FAQPage JSON-LD, from this one list. Plain text, escaped on the page.
const MCP_FAQ = [
  {
    group: 'Counting and filtering',
    q: `How many national parks vs wildlife sanctuaries in India?`,
    a: `101 national parks, 560 sanctuaries (from the gs_wildlife layer, grouped by category)`,
  },
  {
    q: `How many villages are in Bengaluru Urban district?`,
    a: `949 villages (lgd_villages filtered by dtname=BENGALURU URBAN)`,
  },
  {
    q: `How many health facilities are in Bihar?`,
    a: `8,363 facilities: 3,232 sub-centres, 591 PHCs, 74 CHCs (nic_health filtered by state)`,
  },
  {
    q: `How many wards does Chennai have vs Pune?`,
    a: `Chennai: 200, Pune: 58 (from wards_chennai and wards_pune layer metadata)`,
  },
  {
    group: 'Location queries',
    q: `What state, district, and seismic zone is Bengaluru in?`,
    a: `Karnataka, Bengaluru Urban, Seismic Zone II (locate endpoint checks ${LOCATE_N} layers in one call)`,
  },
  {
    q: `Which blocks are in district 571?`,
    a: `10 blocks: Kunigal, Tumakuru, Gubbi, Turuvekere, Tiptur... (lgd_blocks filtered by dtcode11)`,
  },
  {
    group: 'Cross-layer queries',
    q: `How many airports in Bengaluru district? What are their types?`,
    a: `3 airports: HAL (Domestic), Yelahanka AFB (Civil Enclave), Kempegowda International. The MCP locates the district, then filters the airports layer by state and district.`,
  },
  {
    q: `Which airports in Karnataka are near water bodies?`,
    a: `Hubballi Airport (~3 km from Unkal Lake), Mangalore Airport (between Netravathi and Gurupura rivers), Jindal Vijaynagar (~7 km from JSW Reservoir). Cross-references airports + reservoirs layers.`,
  },
  {
    group: 'Spatial queries (multi-step)',
    q: `Which villages in Madhya Pradesh are in eco-sensitive zones?`,
    a: `MP has 4 eco-sensitive zones (Kharmor, Chambal, Orchha, Kheoni). The MCP narrows 47,571 MP villages by district, then tests each against the eco-zone boundaries.`,
  },
  {
    q: `Which districts does NH-44 pass through?`,
    a: `Delhi, UP, MP, Telangana, Karnataka. The MCP samples points along the route and locates the state at each point.`,
  },
  {
    q: `How many hospitals are in flood-prone areas of Assam?`,
    a: `3,909 health facilities in Assam (narrowed by state). For precise flood-zone overlap, the MCP tests hospital points against the India Flood Inventory layer.`,
  },
];
const mcpFaqHtml = MCP_FAQ.map(({ group, q, a }) =>
  `${group ? `      <h3>${esc(group)}</h3>\n` : ''}      <p class="question">${esc(q)}</p>\n      <p class="answer">${esc(a)}</p>\n`).join('\n');

await renderPage('mcp', {
  title: 'MCP Server',
  description:
    `Ask questions about India's geo data in natural language. Connect Claude, ChatGPT, Cursor, VS Code or any MCP client to ${totalLayers} geo layers via the bharatlas MCP server.`,
  url: ORIGIN + '/mcp',
  structuredData: {
    '@context': 'https://schema.org',
    '@graph': [
      crumbs(['MCP server', '/mcp']),
      {
        '@type': 'SoftwareApplication',
        name: 'bharatlas-mcp',
        description: POINT_PROFILES
          ? "MCP server for India's open geo data. 20 tools in the npm package: 10 for reading (list, schema, query, locate, nearby, themes, submissions, downloads, and what is below and on the ground at a point), layer_feedback, and 9 for authoring collect maps (register, create, edit, moderate, import, publish and more). The hosted server at https://bharatlas.com/mcp has the 10 read tools and layer_feedback."
          : "MCP server for India's open geo data. 18 tools in the npm package: 8 for reading (list, schema, query, locate, nearby, themes, submissions, downloads), layer_feedback, and 9 for authoring collect maps (register, create, edit, moderate, import, publish and more). The hosted server at https://bharatlas.com/mcp has the 8 read tools and layer_feedback.",
        url: ORIGIN + '/mcp',
        applicationCategory: 'DeveloperApplication',
        operatingSystem: 'Any',
        offers: { '@type': 'Offer', price: '0', priceCurrency: 'USD' },
        softwareRequirements: 'Any MCP client. None for the hosted server (https://bharatlas.com/mcp); Node.js for the npm package.',
      },
      faqPage(MCP_FAQ.map(({ q, a }) => ({ q, text: a }))),
    ],
  },
}, { MCP_FAQ: mcpFaqHtml });

// Static sitemap.xml from the shared page list (shared/sitemap.mjs). The edge sitemap
// (functions/sitemap.xml.ts) overrides it and adds the layer and community pages.
const sitemapUrls = [...STATIC_PAGES, ...releasePages(releaseIndex)];
const sitemapXml = urlset(sitemapUrls);
await writeFile(resolve(WEB, 'public', 'sitemap.xml'), sitemapXml);
console.log(`wrote sitemap.xml (${sitemapUrls.length} static URLs)`);
