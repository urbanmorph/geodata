// /mcp layout (owner-approved 2026-12-10): three install cards first, a short "Try asking" list,
// one table of the hosted tools, and everything else in collapsed <details>, all in one column.
import { readFileSync } from 'node:fs';
import { describe, it, expect } from 'vitest';

const read = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8');
const html = read('../mcp.html');
const template = read('../mcp.template.html');
const main = html.slice(html.indexOf('<main'), html.indexOf('</main>'));
const CHATGPT = 'https://chatgpt.com/plugins/plugin_asdk_app_6b17fb176e588191a90a82f0d3799393';
// The point lookups (ground_at, surface_at) show only in a build with POINT_PROFILES on, as on /docs.
const lookupsOn = read('../docs.html').includes('/api/v1/ground');

describe('/mcp layout', () => {
  it('opens with the three install cards: ChatGPT, Claude, any other assistant', () => {
    const firstH2 = main.indexOf('<h2');
    const cards = [...main.matchAll(/<article class="mcp-card"[^>]*>([\s\S]*?)<\/article>/g)].map((m) => m[1]);
    expect(cards).toHaveLength(3);
    expect(main.indexOf('class="mcp-cards"')).toBeLessThan(firstH2);
    expect(cards[0]).toMatch(/<h2[^>]*>ChatGPT<\/h2>|<h3[^>]*>ChatGPT<\/h3>/);
    expect(cards[0]).toMatch(new RegExp(`<a class="btn btn--fill"[^>]*href="${CHATGPT}"`));
    expect(cards[1]).toMatch(/Claude/);
    expect(cards[1]).toContain('connector directory');
    expect(cards[1]).toContain('custom connector');
    expect(cards[2]).toContain('<code>https://bharatlas.com/mcp</code>');
    expect(cards[2]).toMatch(/<button[^>]*data-copy="https:\/\/bharatlas\.com\/mcp"/);
    expect(cards[2]).toMatch(/no key/i);
  });

  it('the copy button is wired by a module script (no inline script under the CSP)', () => {
    expect(template).toMatch(/<script type="module" src="\/src\/mcp-page\.ts"><\/script>/);
    expect(template).not.toMatch(/<script>(?!\s*<\/script>)/);
  });

  it('has a short "Try asking" list', () => {
    const block = main.slice(main.indexOf('Try asking'), main.indexOf('</ul>', main.indexOf('Try asking')));
    const items = block.match(/<li>/g) ?? [];
    expect(items.length).toBeGreaterThanOrEqual(5);
    expect(items.length).toBeLessThanOrEqual(6);
  });

  it(`lists the ${lookupsOn ? 11 : 9} hosted tools in one table`, () => {
    const tables = main.match(/<table[\s\S]*?<\/table>/g) ?? [];
    expect(tables).toHaveLength(1);
    const tools = [...tables[0].matchAll(/<td><code>([a-z_]+)<\/code><\/td>/g)].map((m) => m[1]);
    const expected = ['list_layers', 'get_layer_schema', 'query_layer', 'locate', 'nearby', 'get_layer_detail',
      'list_categories', 'list_submissions', ...(lookupsOn ? ['ground_at', 'surface_at'] : []), 'layer_feedback'];
    expect(tools.sort()).toEqual(expected.sort());
  });

  it('keeps the rest in collapsed <details>: config, collect tools, how it works, data, links', () => {
    const details = [...main.matchAll(/<details([^>]*)>([\s\S]*?)<\/details>/g)];
    for (const d of details) expect(d[1]).not.toMatch(/\bopen\b/);
    const text = details.map((d) => d[2]).join('\n');
    // config
    expect(text).toContain('claude mcp add --transport http bharatlas https://bharatlas.com/mcp');
    expect(text).toContain('claude_desktop_config.json');
    expect(text).toContain('~/.cursor/mcp.json');
    expect(text).toContain('bharatlas-mcp@latest');
    expect(text).toContain('/plugin install bharatlas@bharatlas');
    // the 9 collect tools
    for (const t of ['register_map', 'list_my_maps', 'create_map', 'get_map', 'get_records', 'edit_map', 'moderate_record', 'import_points', 'publish']) {
      expect(text).toContain(t);
    }
    expect(text).toContain('How it works');
    expect(text).toContain('Data and licences');
    expect(text).toContain('https://www.npmjs.com/package/bharatlas-mcp');
    expect(text).toContain('https://github.com/urbanmorph/geodata/tree/main/mcp');
  });

  it('keeps the #collect anchor that /docs and the npm text link to', () => {
    expect(main).toMatch(/id="collect"/);
  });

  it('has no em-dash in the page', () => {
    expect(main).not.toContain('—');
    expect(main).not.toContain('&mdash;');
  });

  it('one column: no paragraph cap narrower than the boxes on this page', () => {
    const css = template.slice(template.indexOf('<style>'), template.indexOf('</style>'));
    // The shared .page main :is(p, ul, ol) { max-width: var(--measure) } is lifted to the column width here.
    expect(css).toMatch(/main\.sheet :is\(p, ul, ol\) \{ max-width: var\(--mcp-col\); \}/);
    expect(css).toMatch(/main\.sheet > \* \{ max-width: var\(--mcp-col\); \}/);
    expect(css).not.toMatch(/max-width: 720px/);
  });
});
