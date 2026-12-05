import { describe, it, expect } from 'vitest';
import { embedIframeHtml, isEmbedPath, isViewPath, urlAfterCloseMap, titleAfterCloseMap, nextStateOnClose, catalogVisibleOnLoad, closeGoesBack } from '../src/embed-snippet';

describe('embed-snippet — embedIframeHtml', () => {
  it('emits a sane iframe snippet with the encoded layer id', () => {
    const html = embedIframeHtml('lgd_states', 'https://bharatlas.com');
    expect(html).toMatch(/^<iframe /);
    expect(html).toContain('src="https://bharatlas.com/embed/lgd_states"');
    expect(html).toContain('width="100%"');
    expect(html).toContain('height="520"');
    expect(html).toContain('loading="lazy"');
    expect(html).toContain('allowfullscreen');
  });

  it('URL-encodes spicy ids in the src', () => {
    expect(embedIframeHtml('wards@chennai', 'https://x')).toContain('src="https://x/embed/wards%40chennai"');
  });
});

describe('embed-snippet — isEmbedPath', () => {
  it('recognises /embed/<id>', () => {
    expect(isEmbedPath('/embed/lgd_villages')).toEqual({ embed: true, layerId: 'lgd_villages' });
  });

  it('recognises a trailing slash', () => {
    expect(isEmbedPath('/embed/lgd_villages/')).toEqual({ embed: true, layerId: 'lgd_villages' });
  });

  it('decodes URI-encoded ids', () => {
    expect(isEmbedPath('/embed/wards%40chennai')).toEqual({ embed: true, layerId: 'wards@chennai' });
  });

  it('rejects bare /embed', () => {
    expect(isEmbedPath('/embed')).toEqual({ embed: false });
    expect(isEmbedPath('/embed/')).toEqual({ embed: false });
  });

  it('rejects unrelated paths', () => {
    expect(isEmbedPath('/about')).toEqual({ embed: false });
    expect(isEmbedPath('/')).toEqual({ embed: false });
  });

  it('rejects nested paths under /embed/<id>/something', () => {
    expect(isEmbedPath('/embed/lgd_villages/extra')).toEqual({ embed: false });
  });
});

describe('isViewPath', () => {
  it('recognises /view/<id>', () => {
    expect(isViewPath('/view/lgd_villages')).toEqual({ view: true, layerId: 'lgd_villages' });
  });
  it('recognises a trailing slash', () => {
    expect(isViewPath('/view/lgd_villages/')).toEqual({ view: true, layerId: 'lgd_villages' });
  });
  it('decodes URI-encoded ids', () => {
    expect(isViewPath('/view/wards%40chennai')).toEqual({ view: true, layerId: 'wards@chennai' });
  });
  it('rejects bare /view + nested paths + unrelated routes', () => {
    expect(isViewPath('/view')).toEqual({ view: false });
    expect(isViewPath('/view/')).toEqual({ view: false });
    expect(isViewPath('/view/lgd_villages/extra')).toEqual({ view: false });
    expect(isViewPath('/about')).toEqual({ view: false });
  });
});

describe('titleAfterCloseMap', () => {
  // Paired with urlAfterCloseMap — when the URL flips back to /, the browser
  // tab title also has to flip back from the per-layer "lgd states · bharatlas"
  // (injected by the /view/<id> edge function) to the home title. Otherwise
  // the URL bar shows / but the tab still says "lgd states · bharatlas".
  const HOME = "India's open atlas · view, verify, contribute · bharatlas";

  it('returns the home title when closing a /view/<id> path', () => {
    expect(titleAfterCloseMap('/view/lgd_states', '', HOME)).toBe(HOME);
    expect(titleAfterCloseMap('/view/soi_subdistricts', '', HOME)).toBe(HOME);
  });
  it('returns the home title when closing a #view/<id> hash', () => {
    expect(titleAfterCloseMap('/', '#view/lgd_states', HOME)).toBe(HOME);
  });
  it('returns null when no close trigger fired (caller leaves title alone)', () => {
    expect(titleAfterCloseMap('/', '', HOME)).toBeNull();
    expect(titleAfterCloseMap('/about', '', HOME)).toBeNull();
    expect(titleAfterCloseMap('/preview', '', HOME)).toBeNull();
  });
});

describe('nextStateOnClose', () => {
  // Regression: shipped a bug where main.ts called urlAfterCloseMap +
  // history.replaceState BEFORE titleAfterCloseMap. replaceState mutated
  // location.pathname from /view/<id> → /, so titleAfterCloseMap then
  // saw the post-mutation '/', returned null, and the tab title stuck on
  // the per-layer string injected by the /view/<id> edge function.
  //
  // Combining URL + title into one pure decision computed BEFORE any
  // mutation makes the ordering bug structurally impossible: the caller
  // applies both fields from the snapshot, never re-reads location.
  const HOME = "India's open atlas · view, verify, contribute · bharatlas";

  it('returns both new URL and new title when closing a /view/<id> path', () => {
    expect(nextStateOnClose('/view/lgd_states', '', '', HOME)).toEqual({
      url: '/',
      title: HOME,
    });
  });
  it('returns both new URL and new title when closing a #view/<id> hash', () => {
    expect(nextStateOnClose('/', '#view/lgd_states', '', HOME)).toEqual({
      url: '/',
      title: HOME,
    });
  });
  it('preserves query string on path-close', () => {
    expect(nextStateOnClose('/view/lgd_states', '', '?q=1', HOME)).toEqual({
      url: '/?q=1',
      title: HOME,
    });
  });
  it('returns null title on non-view URLs so caller leaves title alone', () => {
    expect(nextStateOnClose('/about', '', '', HOME)).toEqual({
      url: '/about',
      title: null,
    });
  });
});

describe('urlAfterCloseMap', () => {
  // Decides what the URL should become when the user closes the map overlay.
  // Three call-sites all funnel through here so the URL-bar always matches
  // what the user is looking at (catalog).
  it('strips a #view/<id> hash but keeps the original path + query', () => {
    // Hash-based: user was on / and clicked a card that opened map via hash.
    expect(urlAfterCloseMap('/', '#view/lgd_states', '')).toBe('/');
    expect(urlAfterCloseMap('/', '#view/lgd_states', '?foo=1')).toBe('/?foo=1');
  });
  it('returns to / when closing a /view/<id> path (the back-button URL bug)', () => {
    // Path-based: user landed at /view/<id> via shared link or clicked View
    // map → on the home page (anchor navigation). Without this, the URL bar
    // stays at /view/<id> while the displayed page is the catalog.
    expect(urlAfterCloseMap('/view/lgd_states', '', '')).toBe('/');
    expect(urlAfterCloseMap('/view/soi_subdistricts', '', '')).toBe('/');
  });
  it('preserves the query string on path-close so deep links survive', () => {
    expect(urlAfterCloseMap('/view/lgd_states', '', '?embed=1')).toBe('/?embed=1');
  });
  it('returns unchanged for non-view paths (defensive no-op)', () => {
    expect(urlAfterCloseMap('/', '', '')).toBe('/');
    expect(urlAfterCloseMap('/about', '', '?q=1')).toBe('/about?q=1');
  });
});

describe('catalogVisibleOnLoad', () => {
  it('is true on the home page, false where the map covers it', () => {
    expect(catalogVisibleOnLoad('/')).toBe(true);
    expect(catalogVisibleOnLoad('/view/lgd_states')).toBe(false);
    expect(catalogVisibleOnLoad('/embed/lgd_states')).toBe(false);
  });
});

// Audit B1: "← back" went home, losing the reader's place on /layers. It goes
// back when this tab came from another bharatlas page, and home otherwise.
describe('closeGoesBack', () => {
  const origin = 'https://bharatlas.com';
  const here = 'https://bharatlas.com/view/airports';
  it('goes back to the bharatlas page this tab came from', () => {
    expect(closeGoesBack('https://bharatlas.com/layers', origin, here, 3)).toBe(true);
    expect(closeGoesBack('https://bharatlas.com/', origin, here, 2)).toBe(true);
    expect(closeGoesBack('https://bharatlas.com/view/lgd_states', origin, here, 2)).toBe(true);
  });
  it('goes home from a shared link, another site, or a new tab', () => {
    expect(closeGoesBack('', origin, here, 1)).toBe(false);
    expect(closeGoesBack('', origin, here, 4)).toBe(false);
    expect(closeGoesBack('https://www.google.com/', origin, here, 3)).toBe(false);
    // opened in a new tab: the referrer is ours but there is nothing to go back to
    expect(closeGoesBack('https://bharatlas.com/layers', origin, here, 1)).toBe(false);
  });
  it('goes home when the referrer is this same map (back would land on it again)', () => {
    expect(closeGoesBack(here, origin, here, 2)).toBe(false);
    expect(closeGoesBack(here, origin, here + '#x', 2)).toBe(false);
  });
  it('survives a referrer that is not a URL', () => {
    expect(closeGoesBack('not a url', origin, here, 2)).toBe(false);
  });
});
