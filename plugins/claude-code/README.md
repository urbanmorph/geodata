# bharatlas plugin for Claude Code and Antigravity

Wraps the [bharatlas-mcp](https://www.npmjs.com/package/bharatlas-mcp) server as a plugin for Claude Code (`.claude-plugin/plugin.json`) and Google Antigravity (`.antigravity-plugin/plugin.json`), sharing the skill in `skills/bharatlas/SKILL.md`, so your assistant can query India's open geo data and author your own maps without you touching an API.

## What it does

Adds 20 MCP tools: 10 read tools, layer_feedback, and 9 for collect:

**Read (no auth):** query curated geo layers (state to village boundaries, city wards, forests, wildlife, rivers, reservoirs, hospitals, highways, airports, floods, seismic and eco zones, pincodes) and community submissions; locate any lat/lng across all admin levels and zones; ask what is below or on the ground at a point in one call (`ground_at`, `surface_at`); find nearby features; download in Parquet, PMTiles, GeoJSON, KML or Shapefile.

**Author (collect):** create a map online at collect.bharatlas.com, register its share link here, then review contributions and submit approved points to bharatlas as a layer (reviewed before it appears). What you can do is set by the link scope (view / collect / admin).

The assistant calls the tools automatically when you ask things like:

- "how many villages are in Bengaluru Urban district?"
- "what state, district and seismic zone is this coordinate in?"
- "reservoirs within 50 km of Mysuru"
- "download the Karnataka wards layer as GeoJSON"
- "register my collect admin link and publish the approved points"

## Install

**Claude Code:**

```
/plugin marketplace add urbanmorph/geodata
/plugin install bharatlas@bharatlas
```

Then restart Claude Code (or `/reload-plugins`).

**Google Antigravity (`agy`):**

From a local clone of this repository:

```
agy plugin install ./plugins/claude-code
```

## Updates

The MCP version is pinned in `.mcp.json` and `mcp_config.json` (`bharatlas-mcp@<version>`). When the plugin updates, the pin moves with it, so `npx` fetches the exact new version rather than reusing a stale cached "latest". No manual `npx cache clean` needed.

## Authoring notes

- New maps are created **online** at [collect.bharatlas.com](https://collect.bharatlas.com) (no account, no key). This plugin manages maps you already made, via `register_map`.
- The share link is the credential; the server can only act on maps you register a link for. Admin actions (moderate, edit, import, publish) need the admin link.
- Published maps become community submissions, queryable through this same plugin's read tools.

## Links

- npm: https://www.npmjs.com/package/bharatlas-mcp
- Docs: https://bharatlas.com/docs
- MCP page: https://bharatlas.com/mcp
- Source: https://github.com/urbanmorph/geodata

MIT licensed.
