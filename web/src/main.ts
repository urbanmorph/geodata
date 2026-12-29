// Tiny entry: hash-based map routing.
// Map code is in a separate chunk; only loaded when the user opens a map.
import { isEmbedPath, isViewPath, nextStateOnClose, catalogVisibleOnLoad, closeGoesBack } from './embed-snippet';
import { fetchLayerIndex, filterCards, type CardLike } from './catalog-filter';
import { noteAnswer, noteOpened, noteSearch } from './search-log';
import { pointIn } from './point-query';
import { openDialog, closeDialog } from '../../shared/modal';
import { refreshLiveCounts } from './live-counts';
import { showLayerError } from './layer-errors';
import { wireFindMyWard } from './find-my-ward';
import { escapeHtml, fetchWithTimeout } from './util';
import { fitQuickSearch, wireOpenFile, rotateFullExamples } from './home-hero';
import { handOffFile, wireDropAnywhere } from './file-handoff';
import { fetchWardIndex } from './ward-index';
import { rankHits, hitsHtml, moveActive, allLayersUrl, focusOnSlash, matchSummaryHtml, type Hit } from './search-pop';
import { liftOnFocus } from './search-lift';

// The crawler-only `.view-seo` article that /view/<id>'s Pages Function
// injects is NOT removed on hydrate — doing so shrank the body and was the
// dominant CLS source on /view/<id> pages (CWV poor). It sits behind the
// position:fixed map overlay. It IS removed when the user closes the overlay
// (see hideMap), otherwise it lingers above the catalog view once the URL is
// rewritten to '/'. That close-time removal is inside a user gesture, so it's
// excluded from CLS.

const overlay = document.getElementById('map-overlay')!;
const mapTitle = document.getElementById('map-title')!;
const mapCloseBtn = document.getElementById('map-close') as HTMLButtonElement;

// Dynamic imports are cached by the loader, so we don't need our own cache.
const loadMap = () => import('./map');
// Start the catalog fetch alongside the map chunk (the map needs both).
const warmCatalog = () => void import('./catalog').then((m) => m.getCatalog()).catch(() => {});

// /embed/<layerId>: Cloudflare Pages rewrites the path to /index.html, so the
// same bundle serves both contexts. Detect via the unrewritten URL.
{
  const probe = isEmbedPath(location.pathname);
  if (probe.embed) {
    document.body.classList.add('embed');
    // noindex duplicate embed pages; Google honors JS-set robots meta for
    // client-rendered pages.
    const m = document.createElement('meta');
    m.name = 'robots';
    m.content = 'noindex, nofollow';
    document.head.appendChild(m);
    if (!location.hash.startsWith('#view/')) {
      history.replaceState(null, '', `#view/${encodeURIComponent(probe.layerId)}`);
    }
  }
}

// /view/<layerId>: Cloudflare Pages Function (functions/view/[id].ts) serves
// the home HTML with per-layer og:image and JSON-LD Dataset baked in for
// social-card crawlers. Same browser bundle — open the layer directly
// without touching the URL so the canonical /view/<id> stays shareable.
const viewProbe = isViewPath(location.pathname);

// Each show and hide is a new generation: a show still waiting for the map's
// code when the map is closed stops there (no layer opened in a hidden overlay).
let shows = 0;

async function showMap(layerId: string) {
  const show = ++shows;
  overlay.classList.add('open');
  openDialog(overlay);
  document.body.style.overflow = 'hidden';
  try {
    const m = await loadMap();
    if (show !== shows) return; // closed meanwhile
    // The map's code (MapLibre) has just run; build the map in a task of its
    // own, so the two aren't one long task on a slow phone.
    await new Promise((r) => setTimeout(r));
    if (show !== shows) return;
    await m.openLayer(layerId, { titleEl: mapTitle });
  } catch (e) {
    if (show !== shows) return;
    // The map's own code is a separate download, and the catalog another: with no
    // connection they can't load, so say why instead of leaving "loading map…" up.
    showLayerError(document.getElementById('map')!, e);
  }
}

// Mirrors the prerendered <title> in web/index.html. If that changes,
// update here too — kept as a constant so tab-title restoration on map
// close doesn't depend on a meta tag or a server roundtrip.
const HOME_TITLE = "India's open atlas: every boundary, one search away · bharatlas";

async function hideMap() {
  shows++; // a show still loading the map stops
  // Hands focus back to what opened the map (or out of it) before hiding it.
  closeDialog(overlay);
  overlay.classList.remove('open');
  document.body.style.overflow = '';
  document.body.classList.remove('view-first'); // the home page under the map, laid out again
  (await loadMap()).closeLayer();
  // The crawler-only SEO article (.view-seo, server-injected on /view/<id>)
  // must not linger above the catalog view once the map is closed and the URL
  // is rewritten back to '/'. Removing it here is inside a user gesture, so
  // it's excluded from CLS — unlike removing it on hydrate, which was the
  // CWV regression that made us stop touching it on load.
  document.querySelector('.view-seo')?.remove();
  refreshLiveCounts();
  // Snapshot location BEFORE any mutation. The earlier two-call version
  // (urlAfterCloseMap + replaceState, then titleAfterCloseMap) read the
  // post-mutation '/' pathname for the title decision and stuck the tab
  // title on the per-layer string.
  const next = nextStateOnClose(location.pathname, location.hash, location.search, HOME_TITLE);
  const current = location.pathname + location.hash + location.search;
  if (next.url !== current) {
    history.replaceState(null, '', next.url);
  }
  if (next.title !== null && next.title !== document.title) {
    document.title = next.title;
  }
}

// Closing a /view/<id> map opened from another bharatlas page in this tab goes
// back to it, so the reader keeps their place (a /layers scroll, the home
// search); the browser restores it. Opened any other way (a shared link, a
// search result, a new tab), there is nothing of ours to go back to: the
// button says Home and closes to the home page as before (audit B1).
const closeGoesToPrevious = viewProbe.view &&
  closeGoesBack(document.referrer, location.origin, location.href, history.length);
if (viewProbe.view && !closeGoesToPrevious) mapCloseBtn.textContent = 'Home';

function closeMap() {
  if (!closeGoesToPrevious || !isViewPath(location.pathname).view) { void hideMap(); return; }
  history.back();
  // Should back not leave the page after all, close to home as before. A page
  // that does leave cancels this (pagehide), also when kept in the back-forward cache.
  const fallback = setTimeout(() => { if (overlay.classList.contains('open')) void hideMap(); }, 2000);
  addEventListener('pagehide', () => clearTimeout(fallback), { once: true });
}

function handleHash() {
  const m = location.hash.match(/^#view\/(.+)$/);
  if (m) {
    showMap(decodeURIComponent(m[1]));
  } else if (overlay.classList.contains('open')) {
    hideMap();
  }
}

mapCloseBtn.addEventListener('click', closeMap);
// Escape closes what is open on the map first, and the map only when nothing is.
window.addEventListener('keydown', async (e) => {
  if (e.key !== 'Escape' || !overlay.classList.contains('open')) return;
  if (!(await loadMap()).closeTopSurface()) closeMap();
});
window.addEventListener('hashchange', handleHash);
handleHash();
if (viewProbe.view) { warmCatalog(); showMap(viewProbe.layerId); }

// The hero's India map: its theme switch is a small chunk of its own.
const indiaMap = document.querySelector<HTMLElement>('[data-india-map]');
if (indiaMap) void import('./india-map').then((m) => m.initIndiaMap(indiaMap));

// Home "Find my ward". Static import, not dynamic: the location must be
// requested synchronously in the tap or iOS drops it (find-my-ward.ts).
const findWardBtn = document.getElementById('find-my-ward');
const findWardStatus = document.getElementById('find-ward-status');
if (findWardBtn && findWardStatus) {
  wireFindMyWard(findWardBtn, findWardStatus, {
    geolocation: 'geolocation' in navigator ? navigator.geolocation : undefined,
    fetch: (url) => fetchWithTimeout(url),
    go: (url) => location.assign(url),
  });
}

// Quick searches: one line, shuffled (home-hero.ts). "Open a file" picks a
// file here and hands it to /preview, as a drop does (below).
const quickNav = document.querySelector<HTMLElement>('.quick-search');
if (quickNav) fitQuickSearch(quickNav);
// "all 665 wildlife areas, all 10,843 hospitals": two picked at random each visit, like the pills.
const fullLine = document.querySelector<HTMLElement>('.limits');
if (fullLine) rotateFullExamples(fullLine);
const openFile = document.getElementById('open-file') as HTMLAnchorElement | null;
const openFileInput = document.getElementById('open-file-input') as HTMLInputElement | null;
if (openFile && openFileInput) wireOpenFile(openFile, openFileInput, (file) => void handOffFile(file));

// Answer-first search: "ward 9 ahmedabad" shows "Ward 9, Ahmedabad is
// Naranpura" above the results. The parser and city list load only once a
// query has "ward" and a number; each city's ward index is fetched once
// (ward-index.ts). A ward or area by name ("Husainabad") is answered from
// /ward-names.json (ward-names.ts), before "Request this layer" is offered. A town ("Panaji") is answered
// from /town-index.json (town-names.ts): a whole town name before a ward name, a ward name before the start
// of a town's.
const wardBox = document.getElementById('ward-answer');
let wardSeq = 0;
/** A JSON file fetched once, the first time a search needs it; a failed fetch is tried again next time. */
function fetchOnce<T>(url: string): () => Promise<T | null> {
  let p: Promise<T | null> | null = null;
  return () => (p ??= fetch(url)
    .then((r) => (r.ok ? (r.json() as Promise<T>) : null))
    .catch(() => { p = null; return null; }));
}
const fetchWardNames = fetchOnce<import('./ward-names').WardNames>('/ward-names.json');
const fetchTowns = fetchOnce<import('./town-names').TownIndex>('/town-index.json');
/** A JSON file by name, fetched once each (the ward search's files: a shard, a town's wards). */
function fetchEach<T>(dir: string): (name: string) => Promise<T | null> {
  const got = new Map<string, () => Promise<T | null>>();
  return (name) => {
    let f = got.get(name);
    if (!f) got.set(name, (f = fetchOnce<T>(`/${dir}/${encodeURIComponent(name)}.json`)));
    return f();
  };
}
const fetchWardShard = fetchEach<import('./town-names').WardEntry[]>('ward-search');
const fetchTownWards = fetchEach<[string, string, number, number, number, number][]>('town-wards');

const fetchExtents = fetchOnce<{ extents: Record<string, [number, number, number, number]> }>('/api-data/layer-extents.json');
const fetchPlaceNames = fetchOnce<{ major: number; names: string[] }>('/api-data/place-names.json');
let spelling: import('./home-search').Spelling | null = null;
const HOME_WAIT_MS = 250; // past a pause in typing: the place files are read by range request

/** The ward map a town of this name is on (home-search.ts WardsOf). */
const wardsOf = (t: typeof import('./town-names'), towns: import('./town-names').TownIndex) =>
  (p: { name: string; context: string }): string | null => {
    const town = t.findTowns(towns, p.name).find((x) => x.exact && (!p.context || p.context.endsWith(x.state)));
    return town ? t.townHref(town) : null;
  };

/** A place anywhere in India, a layer at a place, or the closest spelling (home-search.ts), when no ward, town or
 *  pincode answers; '' for none. `showLayersFor`: the layer list, for a search whose spelling was put right. */
async function placeAnswer(raw: string, live: () => boolean, showLayersFor: (q: string) => void): Promise<{ html: string; near: boolean }> {
  const none = { html: '', near: false };
  await new Promise((r) => setTimeout(r, HOME_WAIT_MS));
  if (!live()) return none;
  const [h, p, index, extents] = await Promise.all([import('./home-search'), import('./place-search'), fetchLayerIndex(), fetchExtents()]);
  const places = await p.fetchPlaces();
  if (!live()) return none;
  const rows = index.map((r) => ({ id: /^\/view\/([^?#]+)/.exec(r.h)?.[1] ?? '', title: r.t, href: r.h, primary: r.p, body: r.b }));
  const { totalLayers } = filterCards(index.map((r) => ({ primary: r.p, body: r.b, layers: r.n })), raw.trim().toLowerCase());
  const a = await h.homeAnswer(raw, {
    places, rows, extents: extents?.extents ?? {},
    spelling: async () => {
      if (spelling) return spelling;
      const names = await fetchPlaceNames();
      const s = h.spellingOf(names ?? { major: 0, names: [] }, rows);
      return names ? (spelling = s) : s; // without the names (a failed fetch), only for this search
    },
  }, totalLayers);
  if (!live()) return none;
  if (a?.kind === 'reads') showLayersFor(a.read);
  const near = a?.kind === 'near';
  const [t, towns] = a ? await Promise.all([import('./town-names'), fetchTowns()]) : [];
  if (!live()) return none;
  return { html: h.homeAnswerHtml(a, raw, t && towns ? wardsOf(t, towns) : undefined), near };
}

/** The states and districts of the name searched, as a list; '' for none, or when they could not be read. */
async function bigPlaces(raw: string, live: () => boolean): Promise<string> {
  await new Promise((r) => setTimeout(r, HOME_WAIT_MS));
  if (!live()) return '';
  try {
    const [h, p] = await Promise.all([import('./home-search'), import('./place-search')]);
    return await h.bigPlacesHtml(raw, await p.fetchPlaces());
  } catch {
    return '';
  }
}

async function showWardAnswer(raw: string, showLayersFor: (q: string) => void = () => {}): Promise<void> {
  if (!wardBox) return;
  const seq = ++wardSeq;
  let html = '';
  let near = false;
  const point = pointIn(raw);
  try {
    if (point) {
      wardBox.innerHTML = '<p class="ward-answer__meta">Looking up this point…</p>';
      wardBox.hidden = false;
      const m = await import('./point-answer');
      await new Promise((r) => setTimeout(r, HOME_WAIT_MS));
      if (seq !== wardSeq) return;
      html = m.pointHtml(point, await m.lookUpPoint(point));
    } else if (/ward/i.test(raw) && /\d/.test(raw)) {
      const m = await import('./ward-answer');
      const q = m.parseWardQuery(raw, m.wardCities());
      if (q) {
        const idx = await fetchWardIndex(q.layerId);
        const a = idx && m.wardAnswer(idx, q.number);
        if (a) html = m.wardAnswerHtml(q, a);
      } else {
        // "ward 12 panaji": a town of the all-India or West Bengal ward map
        const [tw, towns] = await Promise.all([import('./town-wards'), fetchTowns()]);
        const tq = towns && tw.townWardNumberQuery(towns, raw);
        if (tq) {
          const found = await Promise.all(tq.towns.map(async (t) => {
            const wards = await fetchTownWards(t.id);
            return wards ? tw.wardByNumber(wards, t, tq.no) : null;
          }));
          html = tw.townWardsHtml(found.filter((w) => w !== null));
        }
      }
    } else if (/[1-9]\d{5}/.test(raw)) {
      const [a, n, s] = await Promise.all([import('./search-answer'), import('./name-index'), import('./map-search')]);
      const pin = a.pincodeIn(raw);
      const index = pin && await s.fetchNameIndex(a.PINCODE_LAYER);
      if (index) html = a.pincodeHtml(pin, await n.openNameIndex(index).search(pin));
    } else if ((raw.match(/[a-z]/gi) || []).length >= 4) {
      const [m, t, tw, a, names, towns] = await Promise.all([import('./ward-names'), import('./town-names'),
        import('./town-wards'), import('./search-answer'), fetchWardNames(), fetchTowns()]);
      const qs = towns ? tw.wardQueries(towns, raw) : [];
      const shards = [...new Set(qs.map((q) => q.shard))];
      const files = Object.fromEntries(await Promise.all(shards.map(async (s) => [s, await fetchWardShard(s)] as const)));
      const wards = names ? m.findWards(names, raw) : [];
      const found = towns ? t.findTowns(towns, raw) : [];
      const townWards = towns ? tw.findTownWardsIn(files, qs, towns) : [];
      // "bandakpur, damoh" asks for the village, not for Damoh's wards; a ward of the town it names comes first
      if (a.wantsVillage(raw, wards, found, townWards)) {
        await new Promise((r) => setTimeout(r, HOME_WAIT_MS));
        if (seq !== wardSeq) return;
        const [h, p] = await Promise.all([import('./home-search'), import('./place-search')]);
        const places = await p.fetchPlaces().then((ps) => h.placeInAddress(raw, ps)).catch(() => []);
        if (places.length) html = h.homeAnswerHtml({ kind: 'places', read: raw, places }, raw);
      }
      if (!html && (html = a.searchAnswerHtml(wards, found, townWards))) {
        // the towns and wards show at once; a state or district of the same name is added below them
        wardBox.innerHTML = html;
        wardBox.removeAttribute('data-near');
        wardBox.hidden = false;
        html += await bigPlaces(raw, () => seq === wardSeq);
      }
    }
    if (!html && !point && seq === wardSeq) {
      wardBox.hidden = true; // no older answer while this one is looked for
      ({ html, near } = await placeAnswer(raw, () => seq === wardSeq, showLayersFor));
    }
  } catch {
    // a chunk or index that failed to load: no answer, and no stale one left showing
    html = point ? '<p class="ward-answer__meta">Could not look up this point. Check your connection and try again.</p>' : '';
    near = !!point; // no answer was given
  }
  if (seq !== wardSeq) return; // a newer keystroke owns the box
  wardBox.innerHTML = html;
  wardBox.toggleAttribute('data-near', near); // not the place asked for: the offer to request a layer stays
  wardBox.hidden = !html;
  if (html && !near) noteAnswer(raw);
}

// Home search: the results popover over /layer-index.json, one entry per
// /layers row (prerender builds it from those rows). Fetched the first time
// the search is focused or hovered, so the home page carries no list.
const searchInput = document.getElementById('catalog-search') as HTMLInputElement | null;
const searchIdle = document.getElementById('search-meta-idle');
const searchMatch = document.getElementById('search-meta-match');
if (searchInput) {
  const pop = document.getElementById('search-pop');
  const resultsBox = document.getElementById('search-results');
  let cards: CardLike[] = [];
  let hits: Hit[] = [];
  const loadIndex = (): Promise<void> =>
    fetchLayerIndex().then((rows) => {
      if (cards.length) return;
      cards = rows.map((r) => ({ primary: r.p, body: r.b, layers: r.n }));
      hits = rows.map((r) => ({ title: r.t, sub: r.s, href: r.h }));
    });
  const warm = () => void loadIndex().catch(() => {});
  searchInput.addEventListener('focus', warm, { once: true });
  searchInput.closest('.search-wrap')?.addEventListener('pointerenter', warm, { once: true });
  // Phones: lift the box under the header so the results stay above the keyboard.
  const searchWrap = searchInput.closest<HTMLElement>('.search-wrap');
  if (searchWrap) liftOnFocus(searchInput, searchWrap);

  let activeHit = -1;
  let query = '';
  let readAs = ''; // the search with its spelling put right, when the layers shown are for that
  const setPop = (open: boolean) => {
    if (!pop) return;
    pop.hidden = !open;
    searchInput.setAttribute('aria-expanded', String(open));
    if (!open) searchInput.removeAttribute('aria-activedescendant');
  };
  // The idle line ("N layers · X downloads …") is hidden while a search shows
  // its match line, never swapped out: live counts patched into it stay.
  const showMatchLine = (on: boolean) => {
    if (searchIdle) searchIdle.hidden = on;
    if (searchMatch) searchMatch.hidden = !on;
  };

  const run = async (): Promise<void> => {
    query = searchInput.value.trim().toLowerCase();
    readAs = '';
    document.body.classList.toggle('searching', !!query);
    if (!query) {
      setPop(false);
      showMatchLine(false);
      return;
    }
    const asked = query;
    try {
      await loadIndex();
    } catch {
      if (asked !== query) return; // cleared or retyped meanwhile
      if (resultsBox) resultsBox.innerHTML = `<p class="search-pop__head">Couldn't load the layer list. <a href="${allLayersUrl(searchInput.value.trim())}">Search all layers</a></p>`;
      setPop(true);
      return;
    }
    if (asked !== query) return; // a newer keystroke is running
    const { matches, totalMatches, totalLayers } = filterCards(cards, query);
    if (resultsBox) resultsBox.innerHTML = hitsHtml(rankHits(hits, matches, query, 6), { rows: totalMatches, layers: totalLayers }, searchInput.value.trim());
    activeHit = -1;
    searchInput.removeAttribute('aria-activedescendant');
    setPop(true);
    if (searchMatch) searchMatch.innerHTML = matchSummaryHtml(totalLayers, searchInput.value.trim());
    showMatchLine(true);
    noteSearch(query);
  };

  /** The layers for a search whose spelling was put right, with what it was read as. */
  const showLayersFor = (fixed: string): void => {
    const { matches, totalMatches, totalLayers } = filterCards(cards, fixed.toLowerCase());
    if (!resultsBox || !totalLayers) return;
    resultsBox.innerHTML = `<p class="search-pop__head">Showing "${escapeHtml(fixed)}" for "${escapeHtml(searchInput.value.trim())}"</p>` +
      hitsHtml(rankHits(hits, matches, fixed, 6), { rows: totalMatches, layers: totalLayers }, fixed);
    if (searchMatch) searchMatch.innerHTML = matchSummaryHtml(totalLayers, fixed);
    activeHit = -1;
    searchInput.removeAttribute('aria-activedescendant');
    readAs = fixed;
    noteAnswer(searchInput.value);
  };
  // Which searches led somewhere: a result opened, by any route (search-log.ts).
  pop?.addEventListener('click', (e) => {
    const t = e.target as Element;
    // in the tap itself, or iOS gives no location: the page's own button does the rest
    if (t.closest('[data-find-ward]')) { setPop(false); findWardBtn?.click(); }
    if (t.closest('.search-hit, .ward-answer a[href]')) noteOpened(searchInput.value);
  });

  searchInput.addEventListener('input', () => {
    void run();
    void showWardAnswer(searchInput.value, showLayersFor);
  });

  // ?q=… support: required for the WebSite SearchAction in JSON-LD (Google's
  // sitelinks search box). Pre-fills the box and opens the results.
  const qParam = new URLSearchParams(location.search).get('q');
  if (qParam) {
    searchInput.value = qParam;
    void run();
    void showWardAnswer(qParam, showLayersFor);
    searchInput.focus();
  }

  // Results popover: arrow keys move, Enter opens (or, with nothing picked,
  // shows every match on /layers), Esc closes; a click outside closes it;
  // "/" focuses search from anywhere on the page.
  searchInput.addEventListener('keydown', (e) => {
    if (e.isComposing) return; // Enter / arrows belong to the IME while it composes (Hindi, Tamil...)
    const opts = Array.from(resultsBox?.querySelectorAll<HTMLAnchorElement>('.search-hit') ?? []);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (!opts.length) return;
      e.preventDefault();
      setPop(true);
      activeHit = moveActive(activeHit, e.key, opts.length);
      opts.forEach((o, i) => o.setAttribute('aria-selected', String(i === activeHit)));
      searchInput.setAttribute('aria-activedescendant', opts[activeHit].id);
      opts[activeHit].scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (activeHit >= 0 && opts[activeHit]) { noteOpened(searchInput.value); location.assign(opts[activeHit].href); }
      else if (query) location.assign(allLayersUrl(readAs || searchInput.value.trim()));
    } else if (e.key === 'Escape') {
      setPop(false);
    }
  });
  searchInput.addEventListener('focus', () => { if (query) setPop(true); });
  document.addEventListener('click', (e) => {
    if (!(e.target as Element).closest?.('.search-wrap')) setPop(false);
  });
  focusOnSlash(searchInput);
  // Quick searches ("Try: ...") run in place; without JS they are ?q= links.
  for (const a of document.querySelectorAll<HTMLAnchorElement>('.quick-search a[data-q]')) {
    a.addEventListener('click', (e) => {
      e.preventDefault();
      searchInput.value = a.dataset.q || '';
      searchInput.dispatchEvent(new Event('input'));
      searchInput.focus();
    });
  }
}

// Drag-anywhere on the home page → handOffFile (file-handoff.ts, shared with
// /take-part). "Open a file" (an anchor to /preview) is the click route for the same flow.
wireDropAnywhere();

if (catalogVisibleOnLoad(location.pathname)) refreshLiveCounts();
