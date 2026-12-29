// /layers: the requested layers, then each theme once (scripts/layers-list.mjs writes them). A theme opens to its
// layers in labelled parts: on the ground, below ground, in the air. The box filters every theme with the matcher
// of the home search (catalog-filter), over the same /layer-index.json (the list carries no search text); the
// place buttons keep one of the three parts; ?q= pre-fills the box, and #<theme> opens it.
import { noMatchOffers } from '../../shared/requested-by.mjs';
import { plural } from '../../shared/format.mjs';
import { fetchLayerIndex, filterCards, matchLine, type CardLike } from './catalog-filter';
import { noteOpened, noteSearch } from './search-log';
import { escapeHtml } from './util';
import { focusOnSlash } from './search-pop';
import { markLargeViews } from './large-load';

const all = <T extends HTMLElement>(root: Element | Document, sel: string): T[] => [...root.querySelectorAll<T>(sel)];

/** What Back restores (history.state): the search, the place, the open themes and the parts shown in full. */
type Saved = { q: string; where: string; open: string[]; full: string[]; allRequested: boolean; y: number };

const input = document.getElementById('catalog-search') as HTMLInputElement | null;
const grid = document.getElementById('catalog-grid');
if (input && grid) start(input, grid);

function start(input: HTMLInputElement, grid: HTMLElement): void {
  // How this visit left the list (Back from a map), else the ?q= this page opened with: the home page's search.
  // Either was counted then.
  const saved = (history.state as { layers?: Saved } | null)?.layers;
  const arrivedQuery = saved ? saved.q : new URLSearchParams(location.search).get('q')?.trim() ?? '';
  const empty = document.getElementById('catalog-empty');
  const meta = document.getElementById('search-meta');
  const requested = document.getElementById('requested');
  const places = all<HTMLButtonElement>(document, '[data-where]');
  markLargeViews(document);

  const items = all(grid, '.lyr').map((el) => ({
    el,
    layers: Number(el.dataset.layers) || 1,
    part: el.closest<HTMLElement>('.part')!,
    theme: el.closest<HTMLElement>('.theme')!,
  }));
  const themes = all(grid, '.theme').map((el) => ({
    el,
    btn: el.querySelector<HTMLButtonElement>('.theme__toggle')!,
    n: el.querySelector<HTMLElement>('.theme__n')!,
    split: el.querySelector<HTMLElement>('.theme__split')!,
    parts: all(el, '.part').map((part) => ({ el: part, n: part.querySelector<HTMLElement>('.part__n')! })),
  }));
  // What the build wrote, put back when the filter clears.
  const baked = new Map(themes.flatMap((t) => [t.n, t.split, ...t.parts.map((p) => p.n)]).map((el) => [el, el.textContent]));

  let where = 'all';
  // The themes the reader opened, kept while a search opens its own.
  const opened = new Set<HTMLElement>();
  const setOpen = (t: { el: HTMLElement; btn: HTMLElement }, on: boolean): void => {
    t.el.classList.toggle('open', on);
    t.btn.setAttribute('aria-expanded', String(on));
  };

  // The search text, matched to the layers by id once the index arrives. Until then (and without JS) all show.
  let cards: CardLike[] | null = null;
  const loadIndex = (): Promise<void> =>
    fetchLayerIndex().then((rows) => {
      if (cards) return;
      const byId = new Map(rows.map((r) => [r.i, r]));
      cards = items.map(({ el, layers }) => {
        const e = byId.get(el.dataset.id || '');
        return { primary: e?.p ?? '', body: e?.b ?? '', layers };
      });
    });

  /** `elsewhere`: how many layers match outside the chosen place. */
  const showEmpty = (query: string | null, elsewhere = 0): void => {
    if (!empty) return;
    empty.hidden = query == null;
    if (query == null) return;
    if (elsewhere) {
      empty.innerHTML = `No layers ${escapeHtml(placeName(where))} match "${escapeHtml(query)}", but you can ` +
        `<button type="button" class="link-btn" data-any-place>show all ${plural(elsewhere, 'layer')} that match</button>.`;
      return;
    }
    empty.innerHTML = `No layers match "${escapeHtml(query)}". Try a place or theme, or ` +
      `<button type="button" class="link-btn" data-clear-search>clear the search</button>.` +
      noMatchOffers(query).map((o) => `<span class="catalog-empty__offer"><a href="${escapeHtml(o.href)}">${escapeHtml(o.label)}</a> ` +
        `<small>${escapeHtml(o.hint)}</small></span>`).join('');
  };
  const placeName = (id: string): string => places.find((b) => b.dataset.where === id)?.textContent?.toLowerCase() ?? '';

  const apply = (): void => {
    if (input.value.trim() && !cards) void loadIndex().then(render, render);
    else render();
  };
  const render = (): void => {
    const query = input.value.trim();
    document.documentElement.classList.remove('has-query'); // from here on the filter owns what shows
    // The search looks inside the chosen place, so a word only a description there has is still found.
    const here = items.flatMap((it, i) => (where === 'all' || it.part.dataset.realm === where ? [i] : []));
    const result = query && cards ? filterCards(here.map((i) => cards![i]), query) : null;
    if (result && query !== arrivedQuery) noteSearch(query);
    const shown = new Set(result ? here.filter((_, k) => result.matches[k]) : here);
    const filtered = !!result || where !== 'all';

    const count = new Map<HTMLElement, number>();
    items.forEach((it, i) => {
      it.el.hidden = !shown.has(i);
      if (it.el.hidden) return;
      for (const g of [it.part, it.theme]) count.set(g, (count.get(g) ?? 0) + it.layers);
    });
    for (const t of themes) {
      const parts = t.parts.filter((p) => count.has(p.el));
      t.el.hidden = !parts.length;
      for (const p of t.parts) p.el.hidden = !count.has(p.el);
      setOpen(t, result ? parts.length > 0 : opened.has(t.el));
      if (filtered) {
        t.n.textContent = String(count.get(t.el) ?? 0);
        t.split.textContent = parts.length > 1 ? parts.map((p) => `${count.get(p.el)} ${placeName(p.el.dataset.realm!)}`).join(', ') : '';
        for (const p of parts) p.n.textContent = plural(count.get(p.el)!, 'layer');
      } else for (const el of [t.n, t.split, ...t.parts.map((p) => p.n)]) el.textContent = baked.get(el)!;
    }
    grid.classList.toggle('is-filtered', filtered);
    grid.hidden = shown.size === 0;
    if (requested) requested.hidden = filtered;
    for (const b of places) b.setAttribute('aria-pressed', String(b.dataset.where === where));
    if (result && !shown.size) showEmpty(query, where === 'all' ? 0 : filterCards(cards!, query).totalLayers);
    else showEmpty(null);
    if (!meta) return;
    const place = where === 'all' ? '' : ` ${placeName(where)}`;
    if (result) meta.textContent = matchLine(result.totalLayers, query) + place;
    else if (query) meta.textContent = 'The search did not load. Check your connection, then type again.';
    else meta.textContent = place && `${plural([...shown].reduce((n, i) => n + items[i].layers, 0), 'layer')}${place}`;
  };

  /** #water opens the theme, #below-water its part, #<level> the layer's; #below (an old link) keeps that place. */
  const openHash = (scroll: boolean): void => {
    let id: string;
    try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
    if (!id) return;
    if (places.some((b) => b.dataset.where === id)) { where = id; apply(); return; }
    const target = document.getElementById(id);
    const theme = themes.find((t) => target && t.el.contains(target));
    if (!target || !theme) return;
    if (target.classList.contains('lyr--more')) target.closest('.part')?.classList.add('full');
    opened.add(theme.el);
    if (theme.el.hidden) return; // the search hides it: it opens when the search clears
    setOpen(theme, true);
    if (scroll) target.scrollIntoView();
  };

  const warm = () => void loadIndex().catch(() => {});
  input.addEventListener('focus', warm, { once: true });
  input.addEventListener('input', apply);
  const address = (hash: string): void => history.replaceState(history.state, '', location.pathname + location.search + hash);
  for (const b of places) {
    b.addEventListener('click', () => {
      where = b.dataset.where!;
      if (places.some((p) => location.hash === `#${p.dataset.where}`)) address(''); // an old link to a place
      apply();
    });
  }
  for (const t of themes) {
    t.btn.addEventListener('click', () => {
      const on = !t.el.classList.contains('open');
      setOpen(t, on);
      if (!on && t.el.getBoundingClientRect().top < 0) t.el.scrollIntoView(); // closed from far down its list
      if (input.value.trim()) return;
      if (on) opened.add(t.el); else opened.delete(t.el);
      // The address keeps the open theme, so Back from a map returns to it, and it can be shared.
      if (on || location.hash === `#${t.el.id}`) address(on ? `#${t.el.id}` : '');
    });
  }
  grid.addEventListener('click', (e) => {
    const el = e.target as Element;
    const part = el.closest('[data-show-more]')?.closest('.part');
    if (part) {
      part.classList.add('full');
      part.querySelector<HTMLElement>('.lyr--more a')?.focus(); // the button hides: go on from the next layer
    }
    // A layer opened from a search (search-log.ts): nothing when the box is empty.
    if (el.closest('a[href]')) noteOpened(input.value);
  });
  empty?.addEventListener('click', (e) => {
    const el = e.target as Element;
    if (!el.closest('[data-clear-search], [data-any-place]')) return;
    if (el.closest('[data-clear-search]')) input.value = '';
    where = 'all';
    apply();
    input.focus();
  });
  const more = requested?.querySelector<HTMLButtonElement>('[data-req-more]');
  const moreText = more?.textContent ?? '';
  const showRequested = (on: boolean): void => {
    if (!more) return;
    requested!.classList.toggle('all', on);
    more.setAttribute('aria-expanded', String(on));
    more.textContent = on ? 'Show fewer' : moreText;
  };
  more?.addEventListener('click', () => showRequested(!requested!.classList.contains('all')));

  // Following a link keeps how the list was left, for Back.
  document.addEventListener('click', (e) => {
    if (!(e.target as Element).closest?.('a[href]')) return;
    const layers: Saved = {
      q: input.value.trim(), where, y: scrollY,
      open: [...opened].map((el) => el.id),
      full: all(grid, '.part.full').map((el) => el.id),
      allRequested: !!requested?.classList.contains('all'),
    };
    history.replaceState({ ...history.state, layers }, '');
  }, true);

  input.value = arrivedQuery;
  if (saved) {
    where = saved.where;
    showRequested(saved.allRequested);
    for (const t of themes) if (saved.open.includes(t.el.id)) opened.add(t.el);
    for (const id of saved.full) document.getElementById(id)?.classList.add('full');
    const back = (): void => { render(); scrollTo(0, saved.y); };
    if (arrivedQuery) void loadIndex().then(back, back);
    else back();
  } else {
    openHash(true);
    if (arrivedQuery) apply();
  }
  addEventListener('hashchange', () => openHash(true));
  focusOnSlash(input);
}
