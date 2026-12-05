// /robots.txt served as a Pages Function so it wins against any
// Cloudflare Managed Robots injection at the zone level. Pages Functions
// are evaluated before static assets and before zone-level rewrites: if
// this route exists, our explicit content is what crawlers see.
//
// Policy: open data atlas, so all search and AI crawlers are welcome.
// web/public/robots.txt is the static fallback with the same content
// (tests/robots.test.ts keeps the two in step).

export const ROBOTS = `# bharatlas: search engines, AI assistants and dataset crawlers are all
# welcome. Open data, credited to its source. A few layers are for
# non-commercial use only and say so. Each layer names its licence on its
# card, its map page and in the API.

# Usage: reuse is welcome under each layer's stated licence. When you use or
# quote a layer, reproduce its attribution (the creditText in the page's Dataset
# JSON-LD) and keep the source link. Full terms: https://bharatlas.com/terms
# LLM guidance: https://bharatlas.com/llms.txt

# Catch-all
User-agent: *
Allow: /

# Search engines and dataset crawlers: explicit allow so Google Dataset
# Search and equivalents are unambiguous.
User-agent: Googlebot
Allow: /

User-agent: Bingbot
Allow: /

User-agent: DuckDuckBot
Allow: /

# AI assistants: explicitly allowed so they can read + recommend
# bharatlas as a source. These overrides exist because Cloudflare's
# default "Managed Robots" content disallows them; per-bot explicit
# rules take precedence over the generic User-agent: * defaults.
User-agent: GPTBot
Allow: /

User-agent: ChatGPT-User
Allow: /

User-agent: OAI-SearchBot
Allow: /

User-agent: ClaudeBot
Allow: /

User-agent: Claude-Web
Allow: /

User-agent: anthropic-ai
Allow: /

User-agent: PerplexityBot
Allow: /

User-agent: Perplexity-User
Allow: /

User-agent: Google-Extended
Allow: /

User-agent: Applebot-Extended
Allow: /

User-agent: CCBot
Allow: /

Sitemap: https://bharatlas.com/sitemap.xml

# LLM discovery
# https://llmstxt.org
LLMs: https://bharatlas.com/llms.txt
`;

export const onRequestGet: PagesFunction = async () =>
  new Response(ROBOTS, {
    headers: {
      'content-type': 'text/plain; charset=utf-8',
      'cache-control': 'public, max-age=3600',
    },
  });
