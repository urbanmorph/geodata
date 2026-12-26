// Build-time prerender: produce one large card per admin level.
// Zero JS needed to read or navigate the catalog.
import { mkdir, readFile, rm, writeFile } from 'node:fs/promises';
import { fetchLiveCounts, bakedCounts, mostDownloaded } from './download-counts.mjs';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execSync, execFileSync } from 'node:child_process';
import { TOKENS, MAP_TOKENS, renderNav, FOOTER, DROP_OVERLAY_CSS } from './shared-chrome.mjs';
import { escapeHtml as esc, fmtBytes, fmtCount, fmtDate, fmtInt, plural, unescapeHtml } from '../../shared/format.mjs';
import { layerIsNonCommercial, NC_LABEL, OPEN_DATA_NOTE, OPEN_LICENCES } from '../../shared/licences.mjs';
import { THEMES } from '../../shared/themes.mjs';
import { themeOptionsHtml, licenceOptionsHtml } from './form-options.mjs';
import { requestedFirst } from '../../shared/requested-by.mjs';
import { PARTS, communityItem, curatedItem, itemsOf, layersIn, requestedBox, themeSection } from './layers-list.mjs';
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
import { fetchUsageTotals, homeUsageSuffix } from './usage-totals.mjs';
import { docsStats, layerTotal } from './docs-stats.mjs';
import { expandAliases, buildBodyHaystack, buildPrimaryHaystack, townWords } from '../../shared/search.mjs';
import { publicCatalogJson } from './public-catalog.mjs';
import { buildWardNames } from '../src/ward-names.ts';
import { buildTownIndex, buildWardShards } from '../src/town-names.ts';
import { turnstileSiteKey } from './turnstile-key.mjs';
import { dataErrors, exampleList, formParts, ideaList, ideaSubjects, layerTable, problemList, problemOptions, problemPages, sendPart, sketchesHtml, solutionList, START_LAYERS } from './challenge-page.mjs';
import { IDEAS } from './challenge-ideas.mjs';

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
// The search index (/layer-index.json): one entry per /layers entry, in page
// order, pushed by indexLevel / indexCommunity from the same values the entry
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

/** "1,234 villages": a layer's row count in its level's unit, or '' when unknown. Not escaped. */
const rowsText = (layer, meta) => (layer.rows != null ? `${fmtInt(layer.rows)} ${meta.unit || 'features'}` : '');

/** A curated entry of /layers (layers-list.mjs): the level's primary layer, with its other sources beside it. This
 *  signals plurality at a glance: no single source is "the truth" for boundaries or names (terms.html,
 *  "Limitation of liability"). */
const levelItem = (level) => {
  const primary = pickPrimary(byLevel[level]);
  return curatedItem({
    level, primary, label: LEVEL_META[level].label, count: rowsText(primary, LEVEL_META[level]),
    others: byLevel[level].filter((l) => l !== primary),
  });
};

/** The entry's line in the search index (/layer-index.json). */
function indexLevel(level) {
  const layersForLevel = byLevel[level];
  const meta = LEVEL_META[level];
  const primary = pickPrimary(layersForLevel);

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
  layerIndex.push({ i: primary.id, p: primaryHaystack, b: bodyHaystack, t: meta.label, s: sub, h: `/view/${primary.id}`, n: layersForLevel.length });
}

// Group layers by level (a level's primary layer and its other sources).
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

/** A community layer's line in the search index. */
function indexCommunity(s) {
  const cat = catOf(s.category);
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
// A theme card links to its theme on /layers, with the theme's line.
const themeCard = (id, name, n, href) =>
  `<a class="theme-card" href="${href}">` +
  legendGlyph(id) +
  `<span class="theme-card__name">${esc(name)}</span><span class="theme-card__n"><span class="count">${n}</span> layer${n === 1 ? '' : 's'}</span>` +
  (THEME_DESC[id] ? `<span class="theme-card__desc">${esc(themeDesc(id, WARD_CITY_COUNT))}</span>` : '') +
  `</a>`;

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

const allCategories = new Set([
  ...Object.values(categoryByLevel),
  ...Object.keys(communityByCategory),
]);
const sortedCats = [...new Set([...CATEGORY_ORDER, 'other'])].filter((c) => allCategories.has(c));

// A theme's parts on /layers (layers-list.mjs): in each place, its curated levels (LEVEL_ORDER, a requested one
// first), then its community layers. The search index (/layer-index.json) is filled in the same order.
const themePart = (realm, cat) => {
  const levels = requestedFirst(
    LEVEL_ORDER.filter((lvl) => byLevel[lvl]?.length && categoryByLevel[lvl] === cat && realmByLevel[lvl] === realm.id),
    byLevel,
  );
  const comm = (communityByCategory[cat] || []).filter((s) => realmOf({ id: s.id, category: cat }) === realm.id);
  levels.forEach(indexLevel);
  comm.forEach(indexCommunity);
  return { realm, items: [...levels.map(levelItem), ...comm.map(communityItem)] };
};
const themes = sortedCats.map((id) => ({
  id,
  label: catalog.categories?.[id] || id,
  glyph: legendGlyph(id),
  parts: PARTS.map((realm) => themePart(realm, id)).filter((p) => p.items.length),
}));

// In the air: the live sky over a place is mugilu's job, not a layer.
const MUGILU_NOTE = 'For live air quality, heat, rain and weather warnings over any place in India, see ' +
  '<a href="https://mugilu.live" target="_blank" rel="noopener">mugilu</a>, our sister site.';
const themesHtml = themes
  .map((t) => themeSection({ ...t, notes: { air: `<p class="part__note">${MUGILU_NOTE}</p>` } }))
  .join('\n');
const requestedHtml = requestedBox([...curatedById.values()], (l) => levelItem(l.level), (l) => legendGlyph(catOf(l.category)));
const whereHtml = [{ id: 'all', name: 'All' }, ...PARTS]
  .map(({ id, name }) => `<button type="button" data-where="${id}" aria-pressed="${id === 'all'}">${esc(name)}</button>`)
  .join('');

// Home "Browse by theme": a card per theme, as on /layers (no "All layers" card: the "See all N layers" button does
// that), and one for the community layers (/layers filtered to them).
const homeThemesHtml = `<nav class="theme-grid" aria-label="Themes">${[
  ...themes.map((t) => themeCard(t.id, t.label, layersIn(itemsOf(t.parts)), `/layers#${t.id}`)),
  ...(community.length ? [themeCard('community', 'Community', community.length, '/layers?q=community')] : []),
].join('')}</nav><p class="theme-note">${MUGILU_NOTE}</p>`;

const tmpl = await readFile(resolve(WEB, 'index.template.html'), 'utf8');
const homeDownloads = dlCounts.total;
// API/MCP totals for the home line (shown once past API_SHOW_MIN).
const apiUse = (await fetchUsageTotals()) ?? { api: 0, mcp: 0 };
// Turnstile site key: the test key locally and on pull requests; a deploy build without the real one fails here.
// The map's problem report (layer-feedback.ts), /preview and the /take-part form use it.
const TURNSTILE_SITEKEY = turnstileSiteKey(process.env);
const out = fillTemplate(tmpl, {
  TURNSTILE_SITEKEY,
  THEME_CARDS: homeThemesHtml,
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
    WHERE: whereHtml,
    REQUESTED: requestedHtml,
    THEMES: themesHtml,
    LAYER_TOTAL: String(totalLayers),
    THEME_TOTAL: String(themes.length),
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
console.log(`prerendered /layers: ${themes.length} themes, ${layerIndex.length} rows in the search index, ` +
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
const layersInRealm = (id) => layersIn(themes.flatMap((t) => itemsOf(t.parts.filter((p) => p.realm.id === id))));
const aboutRealmsHtml = REALMS
  .map((r) => ({ ...r, total: layersInRealm(r.id) })).filter((r) => r.total)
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
  ABOUT_THEMES: String(themes.length),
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

// /challenge: the CoRE Stack and bharatlas challenge. Nothing links to it yet (tests/challenge.test.ts).
const challenge = JSON.parse(await readFile(resolve(WEB, 'challenge.json'), 'utf8'));
const challengeErrors = dataErrors(challenge);
if (challengeErrors.length) throw new Error(`web/challenge.json:\n${challengeErrors.join('\n')}`);
const layerLabel = (l) => LEVEL_META[l.level]?.label || l.id;
await renderPage('challenge', {
  title: 'CoRE Stack and bharatlas challenge',
  description: 'Send a problem you want solved, about water, farming, forests or land in India. Or help solve one with CoRE Stack and bharatlas.',
  url: ORIGIN + '/challenge',
}, {
  ...formParts,
  TURNSTILE_SITEKEY,
  CH_SEND_SOLUTION: sendPart(TURNSTILE_SITEKEY, 'Send my solution'),
  CH_PROBLEMS: problemList(challenge.problems),
  CH_PROBLEM_PAGES: problemPages(challenge.problems, sendPart(TURNSTILE_SITEKEY)),
  CH_PROBLEM_OPTIONS: problemOptions(challenge.problems),
  CH_SOLUTIONS: solutionList(challenge.solutions, challenge.problems),
  CH_LAYER_TOTAL: String(totalLayers),
  CH_LAYERS: layerTable(START_LAYERS, catalog, layerLabel),
  CH_IDEA_SUBJECTS: ideaSubjects(IDEAS),
  CH_IDEAS: ideaList(IDEAS, catalog, layerLabel),
  CH_EXAMPLES: exampleList(challenge.examples),
  CH_SKETCHES: sketchesHtml,
});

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
