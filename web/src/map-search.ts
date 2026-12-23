// The search box on a map page: type a place's name or code, pick it from the list, and the map goes there and
// shows a small card about it. The names come from the layer's name index (name-index.ts), so the box needs no
// tile, parquet or server search. Under the map's own names it offers places all over India that this map covers
// (place-search.ts), read only when no name of its own is the whole search. A layer whose features have no names
// (landslides, flood areas) has those alone.
import { escapeHtml } from './util';
import { columnLabel } from './column-label';
import { INDIA_BBOX } from './india-bbox';
import { openNameIndex, type NameIndex, type Place } from './name-index';
import { fetchPlaces, type Bbox, type PlaceHit } from './place-search';
import { pointIn } from './point-query';

export type MapSearchHooks = {
  /** Goes to the place; resolves with the feature's own properties once found on the map, or null. */
  goTo(place: Place, index: NameIndex): Promise<Record<string, unknown> | null>;
  /** Goes to a place that is not one of the map's own (a district on the landslide map); resolves with a line on
   *  what this layer has there and the details of what lies at its middle, or null when overtaken. */
  goToArea(place: Place): Promise<{ line: string; props: Record<string, unknown> | null } | null>;
  /** The highlight goes and the map is whole again. */
  clear(): void;
  /** The rows of the feature's details, as the map's pop-up shows them. */
  rowsHtml(props: Record<string, unknown>): string;
  /** Another panel in the way of the card is closed. */
  makeRoom(): void;
};

/** What the map is: its layer and the part of India it covers. */
export type MapScope = { layerId: string; extent: Bbox };
/** One line of the list: a name on this map, or a place it can be taken to. */
type Hit = { place: Place; area: boolean };

/** Biggest first: a map of one of these offers only the ones inside it. */
const LEVELS = ['lgd_states', 'lgd_districts', 'sbm_wards', 'lgd_subdistricts', 'lgd_blocks', 'lgd_villages', 'lgd_panchayats'];
const VILLAGES = ['lgd_villages', 'lgd_panchayats'];
const MAX_AREAS = 5;

/** Which places suit a map: inside a map of districts, talukas and villages; on one of rivers, roads or forests
 *  (drawn in pieces), nothing as small as a village. */
export function suits(layerId: string, index: NameIndex | null): (p: PlaceHit) => boolean {
  const own = LEVELS.indexOf(layerId);
  const long = !!index?.search.pieces;
  return (p) => p.where && LEVELS.indexOf(p.layer) > own && !(long && VILLAGES.includes(p.layer));
}

const WAIT_MS = 160;
const cache = new Map<string, Promise<NameIndex | null>>();

/** The layer's name index file, or null when it has none. A failed fetch is tried again next time. */
export function fetchNameIndex(layerId: string): Promise<NameIndex | null> {
  let p = cache.get(layerId);
  if (!p) {
    p = fetch(`/api-data/name-index/${encodeURIComponent(layerId)}.json`)
      .then((r) => (r.ok ? (r.json() as Promise<NameIndex>).catch(() => null) : null)) // a page in its place: none
      .catch(() => { cache.delete(layerId); return null; });
    cache.set(layerId, p);
  }
  return p;
}

const flat = (cols: (string | string[])[]): string[] => cols.map((c) => (typeof c === 'string' ? c : c[0]));

/** "Looks in Pincode and Office name": the columns the search reads. */
export function looksIn(search: NameIndex['search']): string {
  const cols = [...new Set(flat([search.name, ...(search.also ?? [])]).map(columnLabel))];
  const last = cols.pop()!;
  return `Looks in ${cols.length ? `${cols.join(', ')} and ${last}` : last}.`;
}

export function resultHtml(p: Place, i: number, kind = ''): string {
  const via = p.via && !p.context.includes(p.via) ? `<span class="map-search__via">${escapeHtml(p.via)}</span>` : '';
  return `<li role="option" id="map-search-${i}" class="map-search__hit" aria-selected="false" data-i="${i}">` +
    `<span class="map-search__name">${escapeHtml(p.name)}${via}</span>` +
    `<span class="map-search__where">${escapeHtml([kind, p.context].filter(Boolean).join(', '))}</span></li>`;
}

/** The address of this map with the place in it, or without: its name (find), where it is (in) and its extent
 *  (bbox), so a link opens that very place and not a namesake, with no search. `area`: it is a place the map is
 *  taken to (a district on the landslide map), not one of the map's own. */
export function findUrl(href: string, place: Place | null, area = false): string {
  const u = new URL(href);
  for (const k of ['find', 'in', 'at', 'bbox', 'area']) u.searchParams.delete(k);
  if (place) {
    u.searchParams.set('find', place.name);
    if (place.context) u.searchParams.set('in', place.context);
    u.searchParams.set('bbox', place.bbox.join(','));
    if (area) u.searchParams.set('area', '1');
  }
  return u.pathname + u.search + u.hash;
}

/** The place a link names (findUrl), or null when it gives no sound extent in India. */
export function placeInUrl(search: string): Place | null {
  const q = new URLSearchParams(search);
  const name = q.get('find')?.trim().slice(0, 100);
  const box = (q.get('bbox') ?? '').split(',').map(Number);
  if (!name || box.length !== 4 || !box.every(Number.isFinite)) return null;
  const [w, s, e, n] = box;
  const [W, S, E, N] = INDIA_BBOX;
  if (w > e || s > n || w < W || e > E || s < S || n > N) return null;
  return { name, context: q.get('in')?.trim().slice(0, 100) ?? '', bbox: [w, s, e, n], via: '' };
}

let close: (() => boolean) | null = null;
let stop: (() => void) | null = null;
/** Escape: closes the open list or card; false when neither was open. */
export const closeMapSearch = (): boolean => close?.() ?? false;

export function mountMapSearch(container: HTMLElement, index: NameIndex | null, scope: MapScope, hooks: MapSearchHooks): void {
  const ix = index && openNameIndex(index);
  const suited = suits(scope.layerId, index);
  const codes = (index?.search.also ?? []).length > 0;
  const label = !index ? 'Go to a place on this map' : codes ? 'Search this map by name or code' : 'Search this map by name';
  container.insertAdjacentHTML('beforeend', `
    <div class="map-search" role="search">
      <div class="map-search__bar">
        <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg>
        <input id="map-search-input" type="text" inputmode="search" enterkeyhint="search" autocomplete="off" autocapitalize="off" spellcheck="false"
          role="combobox" aria-expanded="false" aria-controls="map-search-list" aria-autocomplete="list" aria-label="${label}" placeholder="${label}">
        <button type="button" class="map-search__clear" aria-label="Clear search" hidden>×</button>
      </div>
      <div class="map-search__pop" hidden>
        <ul id="map-search-list" role="listbox" aria-label="Places found"></ul>
        <p class="map-search__note" role="status"></p>
      </div>
    </div>
    <section class="locate-sheet map-find" aria-label="The place you searched for" hidden></section>`);
  const root = container.querySelector<HTMLElement>('.map-search')!;
  const input = root.querySelector('input')!;
  const pop = root.querySelector<HTMLElement>('.map-search__pop')!;
  const list = root.querySelector('ul')!;
  const note = root.querySelector('p')!;
  const clearBtn = root.querySelector<HTMLButtonElement>('.map-search__clear')!;
  const card = container.querySelector<HTMLElement>('.map-find')!;
  // a tap in the box or the card is not a tap on the map under it
  for (const el of [root, card]) {
    for (const ev of ['dblclick', 'mousedown', 'touchstart', 'wheel']) el.addEventListener(ev, (e) => e.stopPropagation(), { passive: true });
  }

  let seq = 0;
  let gone = false; // the map closed
  let timer: ReturnType<typeof setTimeout> | undefined;
  let hits: Hit[] = [];
  let active = -1;
  let shownFor = ''; // the text the list answers

  const options = () => list.querySelectorAll('[role=option]');
  const showPop = (on: boolean): void => {
    pop.hidden = !on;
    input.setAttribute('aria-expanded', String(on && hits.length > 0));
    if (!on) setActive(-1);
  };
  const setActive = (i: number): void => {
    active = i;
    const items = options();
    items.forEach((li, n) => li.setAttribute('aria-selected', String(n === i)));
    if (i >= 0) {
      input.setAttribute('aria-activedescendant', `map-search-${i}`);
      items[i]?.scrollIntoView({ block: 'nearest' });
    } else input.removeAttribute('aria-activedescendant');
  };
  const closeCard = (): void => {
    card.hidden = true;
    card.classList.remove('open');
    card.innerHTML = '';
  };
  const reset = (): void => {
    seq++;
    clearTimeout(timer);
    input.value = '';
    clearBtn.hidden = true;
    hits = [];
    showPop(false);
    if (!card.hidden) {
      closeCard();
      hooks.clear();
      history.replaceState(null, '', findUrl(location.href, null));
    }
  };

  const looks = index ? looksIn(index.search) : 'Looks for districts, towns, talukas and villages.';
  const showHits = (q: string, own: Place[], areas: PlaceHit[]): void => {
    if (q !== shownFor) setActive(-1); // a row chosen in the last list is no row of this one
    shownFor = q; // only now: until the list changes, Enter must not take the last search's result for this one
    hits = [...own.map((place) => ({ place, area: false })), ...areas.map((place) => ({ place, area: true }))];
    list.innerHTML = own.map((p, i) => resultHtml(p, i)).join('') +
      (areas.length && index ? '<li role="presentation" class="map-search__group">Places</li>' : '') +
      areas.map((p, i) => resultHtml(p, own.length + i, p.label)).join('');
  };

  async function run(q: string): Promise<Hit[]> {
    const mine = ++seq;
    const point = pointIn(q);
    if (point) {
      const place = { name: `${point.lat.toFixed(4)}, ${point.lng.toFixed(4)}`, context: '', via: '', bbox: [point.lng, point.lat, point.lng, point.lat] as Bbox };
      showHits(q, [], [{ ...place, layer: '', label: 'Point', where: true }]);
      note.textContent = '';
      showPop(true);
      return hits;
    }
    let failed = false;
    const own = ix ? await ix.search(q).catch(() => { failed = true; return [] as Place[]; }) : [];
    if (mine !== seq) return [];
    let areas: PlaceHit[] = [];
    if (!own.some((p) => p.exact)) {
      if (own.length) { showHits(q, own, []); note.textContent = looks; showPop(true); } // no wait for the rest
      areas = await fetchPlaces().then((ps) => ps.find(q, { within: scope.extent, only: suited, max: MAX_AREAS }))
        .catch(() => { failed = failed || !own.length; return []; });
      if (mine !== seq) return [];
    }
    const kept = active;
    showHits(q, own, areas);
    note.textContent = failed && !hits.length ? 'Search could not load. Check your connection and type again.'
      : hits.length ? looks : `Nothing on this map matches "${q.trim()}". ${looks}`;
    showPop(true);
    if (kept >= 0 && kept < hits.length) setActive(kept);
    return hits;
  }

  async function pick({ place: p, area }: Hit): Promise<void> {
    if (gone) return;
    const mine = ++seq;
    clearTimeout(timer);
    input.value = p.name;
    clearBtn.hidden = false;
    showPop(false);
    hooks.makeRoom();
    history.replaceState(null, '', findUrl(location.href, p, area));
    card.innerHTML = `<button type="button" class="ls-close" aria-label="Close">×</button>` +
      `<h2 class="ls-name" tabindex="-1">${escapeHtml(p.name)}</h2>${p.context ? `<p class="ls-sub">${escapeHtml(p.context)}</p>` : ''}` +
      `<div class="map-find__rows"></div>` +
      `<div class="ls-actions"><button type="button" class="primary" data-act="copy">Copy link</button><button type="button" data-act="back">Whole map</button></div>`;
    card.hidden = false;
    card.classList.add('open');
    card.querySelector<HTMLElement>('.ls-name')!.focus({ preventScroll: true }); // read out, and the next Tab is in the card
    const rows = card.querySelector('.map-find__rows')!;
    if (area || !index) {
      const there = await hooks.goToArea(p);
      if (mine === seq && there) rows.innerHTML = `<p class="map-find__line" role="status">${escapeHtml(there.line)}</p>${there.props ? hooks.rowsHtml(there.props) : ''}`;
      return;
    }
    const props = await hooks.goTo(p, index);
    if (mine === seq && props) rows.innerHTML = hooks.rowsHtml(props);
  }

  input.addEventListener('focus', () => { ix?.warm(); if (hits.length && card.hidden) showPop(true); });
  input.addEventListener('input', () => {
    clearTimeout(timer);
    clearBtn.hidden = !input.value;
    if (!input.value.trim()) { seq++; hits = []; showPop(false); return; }
    timer = setTimeout(() => void run(input.value), WAIT_MS);
  });
  input.addEventListener('keydown', (e) => {
    if (e.isComposing) return;
    if (e.key === 'Escape') {
      if (!pop.hidden) { e.stopPropagation(); showPop(false); }
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (!hits.length) return;
      e.preventDefault();
      if (pop.hidden) showPop(true);
      const n = hits.length;
      setActive(e.key === 'ArrowDown' ? (active + 1) % n : (active <= 0 ? n : active) - 1);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const chosen = !pop.hidden && shownFor === input.value ? hits[Math.max(active, 0)] : undefined;
      if (chosen) void pick(chosen);
      else if (input.value.trim()) { clearTimeout(timer); void run(input.value).then((f) => { if (f.length === 1) void pick(f[0]); }); }
    }
  });
  list.addEventListener('click', (e) => {
    const li = (e.target as Element).closest<HTMLElement>('[data-i]');
    if (li) void pick(hits[Number(li.dataset.i)]);
  });
  clearBtn.addEventListener('click', () => { reset(); input.focus(); });
  card.addEventListener('click', (e) => {
    const b = (e.target as Element).closest('button');
    if (!b) return;
    if (b.dataset.act === 'copy') {
      void navigator.clipboard.writeText(location.href).then(() => { b.textContent = 'Link copied'; }, () => { b.textContent = 'Copy failed'; });
    } else {
      reset();
      if (matchMedia('(hover: hover)').matches) input.focus(); // on a phone the keyboard would cover the map
    }
  });
  root.addEventListener('focusout', (e) => { if (!root.contains(e.relatedTarget as Node | null)) showPop(false); });
  // keep the box focused while a result is pressed, or the list would close before the click lands
  list.addEventListener('pointerdown', (e) => e.preventDefault());

  stop = () => { gone = true; seq++; clearTimeout(timer); };
  close = () => {
    if (!pop.hidden) { showPop(false); return true; }
    if (!card.hidden) { reset(); return true; }
    return false;
  };

  const linked = placeInUrl(location.search);
  const asks = new URLSearchParams(location.search).get('find')?.slice(0, 200);
  if (linked) void pick({ place: linked, area: new URLSearchParams(location.search).has('area') });
  else if (asks) {
    input.value = asks;
    clearBtn.hidden = false;
    void run(asks).then((found) => { if (found.length === 1) void pick(found[0]); });
  }
}

/** Gone with the map: a search or a pick still under way does nothing more. */
export function unmountMapSearch(): void {
  stop?.();
  close = stop = null;
}
