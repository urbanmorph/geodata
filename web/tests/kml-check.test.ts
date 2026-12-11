// @vitest-environment happy-dom
import { describe, it, expect, beforeEach } from 'vitest';
import { kmlOverMyMaps, kmlNoteHtml, wireKmlCheck, MY_MAPS_BYTES, MY_MAPS_ROWS } from '../src/kml-check';

// Google My Maps imports a KML of up to 5 MB and 2,000 rows (support.google.com/mymaps/answer/3024836).
// A larger KML is asked about before it downloads (owner, 2026-12-11, after req_28vHuhFS6T: the 60 MB
// wildlife KML "cant access on google"); other formats just show their size.
describe('kmlOverMyMaps', () => {
  it('is null within both limits, and says which limit a file passes', () => {
    expect(kmlOverMyMaps(1_000_000, 665)).toBeNull();
    expect(kmlOverMyMaps(60_590_750, 665)).toEqual({ bytes: 60_590_750 });
    expect(kmlOverMyMaps(900_000, 10_843)).toEqual({ rows: 10_843 });
    expect(kmlOverMyMaps(MY_MAPS_BYTES + 1, MY_MAPS_ROWS + 1)).toEqual({ bytes: MY_MAPS_BYTES + 1, rows: MY_MAPS_ROWS + 1 });
  });
  it('says nothing when it can\'t know (no size, no rows)', () => {
    expect(kmlOverMyMaps(null, null)).toBeNull();
  });
});

describe('kmlNoteHtml', () => {
  it('names the size and rows, the My Maps limits, and that the bharatlas map shows it all', () => {
    const html = kmlNoteHtml({ bytes: 60_590_750, rows: 665 });
    expect(html).toContain('57.8 MB'); // as the download menu shows it (fmtBytes)
    expect(html).toContain('665');
    expect(html).toMatch(/5 MB and 2,000 rows/);
    expect(html).toMatch(/View map on bharatlas \(this page\) shows all of it/);
    expect(html).not.toContain('—'); // no em-dashes in user copy
  });
});

describe('wireKmlCheck: a KML over the limits asks before it downloads', () => {
  beforeEach(() => { document.body.innerHTML = ''; });
  const link = (bytes: number, rows: number) => {
    document.body.innerHTML = `<a id="k" href="/api/dl/x.kml" download data-fmt="kml" data-bytes="${bytes}" data-rows="${rows}">kml</a>` +
      '<a id="g" href="/api/dl/x.geojson" download data-fmt="geojson" data-bytes="99999999">geojson</a>';
    wireKmlCheck(document);
    return document.getElementById('k') as HTMLAnchorElement;
  };
  const click = (el: HTMLElement) => el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));

  it('a large KML is held and a dialog opens; other formats and small KML go straight through', () => {
    const k = link(60_590_750, 665);
    expect(click(k)).toBe(false); // prevented
    expect(document.querySelector('dialog.kml-check')).not.toBeNull();
    expect(click(document.getElementById('g')!)).toBe(true);
    document.body.innerHTML = '';
    expect(click(link(1_000_000, 50))).toBe(true);
  });

  it('"Download anyway" lets the same link through once', async () => {
    const k = link(60_590_750, 665);
    click(k);
    const go = document.querySelector<HTMLButtonElement>('dialog.kml-check [data-act="download"]')!;
    let passed = false;
    document.addEventListener('click', (e) => { if (e.target === k && !e.defaultPrevented) passed = true; });
    go.click();
    await new Promise((r) => setTimeout(r, 0));
    expect(passed).toBe(true);
  });
});
