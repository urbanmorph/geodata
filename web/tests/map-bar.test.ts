import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { Window } from 'happy-dom';
import { mapBar, mapTitleHtml, mapBarEdits, type MapBarEdit } from '../src/map-bar';

// The map bar (trail, title, meta line, which toolbar items show) is the same
// whether map.ts fills it after the catalog loads or the /view/<id> page carries
// it from the edge. The edge copy gives the bar its final size at first paint,
// so the map below it doesn't jump when the map's code arrives (CLS at tablet widths).

const CAT = {
  categories: { transport: 'Transport & mobility', admin: 'Boundaries' },
  level_meta: {},
  layers: [
    { id: 'airports', level: 'airport', name: 'Airports, airfields and heliports', source: 'OurAirports', rows: 661, category: 'transport', parquet: { url: 'https://x/a.parquet' } },
    { id: 'wards_x', level: 'wards_x', name: 'X Wards (2025)', source: 'X Corp', rows: 369, category: 'admin' },
    { id: 'c_ab', level: null, name: 'Lakes <b>', source: 'Someone', rows: 3 },
  ],
};
const layer = (id: string) => CAT.layers.find((l) => l.id === id)!;

describe('mapBar', () => {
  it('gives the title, meta line and trail the map shows', () => {
    const bar = mapBar(layer('airports'), CAT);
    expect(bar.heading.title).toBe('Airports, airfields and heliports');
    expect(bar.heading.meta).toBe('661 airports · OurAirports');
    expect(bar.crumbsHtml).toContain('class="crumbs map-crumbs"');
    expect(bar.crumbsHtml).toContain('<a href="/layers#transport">Transport &amp; mobility</a>');
  });

  it('shows Filter only for a layer with parquet', () => {
    expect(mapBar(layer('airports'), CAT).filter).toBe(true);
    expect(mapBar(layer('wards_x'), CAT).filter).toBe(false);
  });

  it('labels the locate item from the layer, or leaves it out', () => {
    expect(mapBar(layer('airports'), CAT).locateLabel).toBe('Nearest airport');
    expect(mapBar(layer('wards_x'), CAT).locateLabel).toBe('My ward');
    expect(mapBar(layer('c_ab'), CAT).locateLabel).toBeNull();
  });
});

describe('mapTitleHtml', () => {
  it('is the name then the meta line, escaped', () => {
    expect(mapTitleHtml({ title: 'Lakes <b>', unit: 'features', meta: '3 features · A&B' })).toBe(
      '<span class="map-title__name">Lakes &lt;b&gt;</span> <span class="map-title__meta">3 features · A&amp;B</span>',
    );
  });
});

describe('mapBarEdits on the real overlay markup', () => {
  const template = readFileSync(resolve(__dirname, '../index.template.html'), 'utf8');
  const overlay = template.match(/<div id="map-overlay"[\s\S]*?<\/header>/)![0] + '</div>';

  // The same steps the edge's HTMLRewriter takes (functions/view/[id].ts).
  const apply = (doc: Document, edits: MapBarEdit[]) => {
    for (const [sel, e] of edits) {
      for (const el of doc.querySelectorAll(sel)) {
        if (e.html != null) el.innerHTML = e.html;
        if (e.text != null) el.textContent = e.text;
        if (e.addClass) el.classList.add(e.addClass);
        if (e.attr) el.setAttribute(e.attr[0], e.attr[1]);
      }
    }
  };
  const prefilled = (id: string) => {
    const doc = new Window().document as unknown as Document;
    doc.body.innerHTML = overlay;
    apply(doc, mapBarEdits(mapBar(layer(id), CAT)));
    return doc;
  };
  const shown = (doc: Document) => [...doc.querySelectorAll('.tbtn.shown')].map((b) => b.id);

  it('writes the trail and title as the map does', () => {
    const bar = mapBar(layer('airports'), CAT);
    const doc = prefilled('airports');
    expect(doc.getElementById('map-title')!.innerHTML).toBe(mapTitleHtml(bar.heading));
    expect(doc.getElementById('map-crumbs')!.innerHTML).toBe(bar.crumbsHtml);
  });

  it('shows the toolbar items the layer has, the locate one with its label', () => {
    const doc = prefilled('airports');
    expect(shown(doc)).toEqual(['map-about', 'map-basemap', 'map-download', 'map-filter', 'map-locate']);
    const locate = doc.getElementById('map-locate')!;
    expect(locate.querySelector('.tb-label')!.textContent).toBe('Nearest airport');
    expect(locate.getAttribute('aria-label')).toBe('Nearest airport');
    expect(locate.querySelector('svg')).not.toBeNull(); // the icon stays
  });

  it('leaves out Filter and locate when the layer has neither', () => {
    expect(shown(prefilled('c_ab'))).toEqual(['map-about', 'map-basemap', 'map-download']);
  });
});
