#!/usr/bin/env node

import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import {
  CallToolRequestSchema,
  ListToolsRequestSchema,
} from "@modelcontextprotocol/sdk/types.js";
import { homedir } from "node:os";
import { join } from "node:path";
import { instructionsCore, SKY_POINTER, toolsFor, isReadTool, POINT_PROFILE_TOOLS, readToolRequest, shapeReadResult, toSearchParams, idSegment, pointProfilesOn, resultText, withRetry, FEEDBACK_TOOL, feedbackRequest } from "./read-tools.js";

// The point lookups (ground_at, surface_at): offered unless BHARATLAS_POINT_PROFILES=off.
const POINT_PROFILES = pointProfilesOn(process.env);
import { withClientIds, importSummary } from "./import-records.js";
import { parseShareLink, atLeastScope } from "./collect-links.js";
import { createMapBody } from "./create-map.js";
import { collectStore } from "./collect-store.js";
import { ApiError, ToolError, lastRead, newClientKey, sendRetryingOnce, publishAnswer, explainConflict } from "./collect-writes.js";

/** One version for the server and its user agent; bump with every release (version.test.js). */
const VERSION = "1.9.0";

const API = process.env.BHARATLAS_API || "https://bharatlas.com/api/v1";
/** The site the API belongs to: layer_feedback posts to its /api/layer-feedback. */
const SITE = API.replace(/\/api\/v1\/?$/, "");

// collect (write side): authoring over the collect REST API. The read tools
// need no auth; the collect tools act only on maps whose share link the user
// has registered (register_map) — the link's token scope IS the permission, so
// this server can never touch a map the user does not hold a link to.
const COLLECT_API = process.env.COLLECT_API || "https://collect.bharatlas.com/api/collect/v1";
const COLLECT_API_KEY = process.env.COLLECT_API_KEY || ""; // optional: only for headless create_map
const COLLECT_STORE = process.env.COLLECT_MCP_STORE || join(homedir(), ".bharatlas-mcp.json");

const SERVER_INSTRUCTIONS = `bharatlas MCP server. India's open geo data: curated layers (state to village boundaries, city wards, forests, hospitals, highways, rivers, canals, groundwater, agro-climatic zones, floods, seismic zones) plus community submissions. It also drives collect.bharatlas.com for authoring your own maps (see "Collect" below).

${instructionsCore(POINT_PROFILES)}
${SKY_POINTER}

Collect (author your own map): this server also drives collect.bharatlas.com, the crowd map-capture tool in the bharatlas suite.
- Create maps ONLINE at collect.bharatlas.com: the browser handles the anti-abuse check, so no account and no API key are needed. Point the user there to make one. They get three share links, each with a token in the URL #fragment: admin (full control), collect (add points), view (read published points).
- register_map: paste any collect share link to manage that map here. The link's scope decides what you can do:
  - view link  -> get_map, get_records: read / query / export that map's published points (analyse or back up what has been collected).
  - collect link -> the above; field capture itself is done in the browser on a phone via the collect link.
  - admin link -> everything: edit_map (settings), moderate_record (approve/reject), import_points (bulk data you already hold, with a source + rights), and publish.
- publish submits a collect map's approved points to the bharatlas catalog FOR REVIEW; nothing is auto-approved. A bharatlas maintainer approves the submission before it goes live; the response's status is "pending" until then. Once approved it is queryable through the read tools above (list_submissions, query_layer, locate).
- No accounts: the link is the credential. A tool that needs more than your link allows will say which link you need. create_map is optional and needs COLLECT_API_KEY (request-only); prefer creating online.`;

// The read tools and layer_feedback live in read-tools.js (shared with bharatlas.com/mcp);
// the collect tools need the local credential store, so they are npm-only.
const TOOLS = [
  ...toolsFor(POINT_PROFILES),
  // --- collect (authoring): act only on maps whose share link you registered ---
  {
    name: "register_map",
    title: "Register a collect map",
    annotations: { title: "Register a collect map", readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: false },
    description:
      "Register a collect map so this server can act on it. Paste the whole share link " +
      "(e.g. https://collect.bharatlas.com/c/<id>/admin#<token>). The token in the #fragment sets your scope: " +
      "admin = full control, collect = add points, view = read published. New maps are created online at " +
      "collect.bharatlas.com first (no account or key needed); this registers one you already made.",
    inputSchema: {
      type: "object",
      properties: { link: { type: "string", description: "a collect.bharatlas.com share link with the token in the #fragment" } },
      required: ["link"],
    },
  },
  {
    name: "list_my_maps",
    title: "List my collect maps",
    annotations: { title: "List my collect maps", readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
    description: "List the collect maps you have registered here (local store), each with its scope.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "get_map",
    title: "Get a collect map",
    annotations: { title: "Get a collect map", readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
    description: "A collect map's metadata + record counts, plus a link to open it in collect. Any registered scope.",
    inputSchema: { type: "object", properties: { id: { type: "string", description: "the map (collection) id" } }, required: ["id"] },
  },
  {
    name: "get_records",
    title: "Get a map's records",
    annotations: { title: "Get a map's records", readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
    description:
      "A collect map's records as a GeoJSON FeatureCollection, for reading, analysis, or backup/export. " +
      "view and collect scope return published points; admin can also read pending/rejected via status. " +
      "Each record's properties._photos lists its photo links (public once the point is approved); _ai holds notes a model wrote from the photo (others see only notes the owner accepted). " +
      "properties._rev is the point's version: moderate_record sends it back.",
    inputSchema: {
      type: "object",
      properties: { id: { type: "string" }, status: { type: "string", description: "admin only: pending | published | rejected" } },
      required: ["id"],
    },
  },
  {
    name: "moderate_record",
    title: "Approve or reject a point",
    annotations: { title: "Approve or reject a point", readOnlyHint: false, destructiveHint: true, idempotentHint: true, openWorldHint: false },
    description:
      "Approve or reject one pending point (needs the admin link). Pass the map id it belongs to. " +
      "It sends the point's version as you read it (rev, else the _rev get_records last showed here): a point edited since " +
      "is refused, not moderated, and the error gives it as it is now (current, current_rev). Look again before retrying.",
    inputSchema: {
      type: "object",
      properties: {
        id: { type: "string", description: "the map (collection) id" },
        record_id: { type: "string" },
        status: { enum: ["published", "rejected", "pending"] },
        reason: { type: "string" },
        rev: { type: "integer", description: "the point's _rev as you read it (get_records); default: the one last read here" },
      },
      required: ["id", "record_id", "status"],
    },
  },
  {
    name: "import_points",
    title: "Import points into a map",
    annotations: { title: "Import points into a map", readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: false },
    description:
      "Bulk-import points you already hold into a collect map (needs the admin link). NOT for synthetic data. " +
      "Requires a named source + rights confirmation; each row lands with that source as its provenance. " +
      "Re-running is safe for rows with a client id (the row's own stable id, unique within the map, up to 128 characters): " +
      "a row already imported with that id is updated in place if its data changed and otherwise left alone, so the same import twice adds nothing. " +
      "The client id is the record's `client_id`, else the property named by client_id_field, else (by default) the GeoJSON feature `id`, then an `id` property. " +
      "Rows without one are added again on every run. The result says how many were added, updated and unchanged (per batch of 100 in `batches`). " +
      "Up to 5000 records per call.",
    inputSchema: {
      type: "object",
      properties: {
        id: { type: "string" },
        records: { type: "array", items: { type: "object" }, description: "GeoJSON-like {geometry, properties}, optionally with client_id" },
        source: { type: "string" },
        rights_confirmed: { type: "boolean", description: "you have the right to publish this under the map's licence" },
        client_id_field: { type: "string", description: "property holding each row's stable id (e.g. \"code\"); default: feature id, then an `id` property; \"\" for none" },
      },
      required: ["id", "records", "source", "rights_confirmed"],
    },
  },
  {
    name: "edit_map",
    title: "Edit a collect map",
    annotations: { title: "Edit a collect map", readOnlyHint: false, destructiveHint: true, idempotentHint: true, openWorldHint: false },
    description:
      "Edit a collect map's settings: name/description/purpose/category/data_year/basemap (needs the admin link). " +
      "Licence can only change while the map has no records. " +
      "It saves over the settings as you read them (base_rev, else the settings_rev get_map or the last edit_map gave here): " +
      "if they changed since, nothing is saved; call get_map again and re-apply the edit.",
    inputSchema: {
      type: "object",
      properties: {
        id: { type: "string" }, name: { type: "string" }, description: { type: "string" }, purpose: { type: "string" },
        category: { type: "string" }, data_year: { type: ["integer", "null"] }, basemap: { type: "string" }, license: { type: "string" },
        base_rev: { type: "string", description: "settings_rev from get_map; default: the one last read here (read now if none)" },
      },
      required: ["id"],
    },
  },
  {
    name: "publish",
    title: "Submit a map for review",
    annotations: { title: "Submit a map for review", readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: false },
    description:
      "Submit a collect map's approved points to the bharatlas catalog for review (needs the admin link). " +
      "Nothing goes live automatically: a maintainer approves the submission first; the response status is 'pending' until then, " +
      "and once approved the map is a community layer like any other. Sent again with nothing new, it publishes nothing and " +
      "answers unchanged: true with the earlier submission and a new admin_token for it.",
    inputSchema: { type: "object", properties: { id: { type: "string" } }, required: ["id"] },
  },
  {
    name: "create_map",
    title: "Create a collect map",
    annotations: { title: "Create a collect map", readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: false },
    description:
      "Create a collect map programmatically. Needs COLLECT_API_KEY (the request-only anti-abuse gate); maps made online " +
      "at collect.bharatlas.com need no key. The new map's admin link is registered here automatically. " +
      "A network failure is retried once, safely: the retry returns the same map, never a second one.",
    inputSchema: {
      type: "object",
      properties: {
        name: { type: "string", description: "3-120 chars" },
        purpose: { type: "string", description: "shown to contributors" },
        description: { type: "string" },
        geometry: { type: "array", items: { enum: ["point", "line", "polygon"] }, description: "what contributors may add" },
        fields: { type: "array", items: { type: "object" }, description: "the form for each record (see collect.bharatlas.com/schema/v1.json); a field of type \"photo\" (max_photos 1-3) asks for photos" },
        mode: { enum: ["form", "form_ai", "photos_ai"], description: "how people collect: form (default); form_ai = form plus notes a model writes from the photo, for the owner to check; photos_ai = people only take photos and the model fills the form (places only). AI modes need a photo field." },
        license: { type: "string", description: "open licence id (CC0-1.0, CC-BY-4.0, CC-BY-SA-4.0, ODbL-1.0, ODC-PDDL-1.0, GODL-India, CDLA-Permissive-2.0); default CC0-1.0, and the answer names the licence used" },
        category: { type: "string" },
        data_year: { type: "integer" },
        moderation: { type: "boolean", description: "default true: points wait for approval" },
        basemap: { enum: ["positron", "satellite", "topo"] },
      },
      required: ["name", "purpose", "geometry", "fields"],
    },
  },
];

// One HTTP helper for the read API and collect. fetch follows redirects and
// times out; a reply that is not JSON becomes a rejected promise (the old
// https.get helper threw inside the 'end' callback and crashed the server).
// The API counts MCP use per layer by this header (web/functions/lib/usage.ts); the
// smoke test sends "bharatlas-mcp-test" so its calls are not counted.
const USER_AGENT = process.env.BHARATLAS_MCP_UA || `bharatlas-mcp/${VERSION}`;

async function request(method, url, { headers = {}, body, idempotent = false } = {}) {
  const init = { method, headers: { "user-agent": USER_AGENT, ...headers } };
  if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers["content-type"] = "application/json";
  }
  const send = () => fetch(url, { ...init, signal: AbortSignal.timeout(30_000) });
  // A read is sent once more after a passing 429/502/503; a write only when the
  // server makes a repeat harmless (create_map's client_key), after a network
  // failure, timeout or 502/503.
  const res = method === "GET" ? await withRetry(send) : idempotent ? await sendRetryingOnce(send) : await send();
  const text = await res.text();
  let parsed;
  try { parsed = text ? JSON.parse(text) : {}; } catch { parsed = { raw: text }; }
  if (!res.ok) throw new ApiError(res.status, parsed, parsed.error || `HTTP ${res.status}: ${text.slice(0, 200)}`);
  return parsed;
}

async function callApi(path, params = {}) {
  const qs = toSearchParams(params).toString();
  return request("GET", `${API}${path}${qs ? `?${qs}` : ""}`);
}

// ---- collect: local credential store + scoped auth --------------------------

// The store holds share-link tokens (admin ones included): owner-only, never
// reset when unreadable, saved all or nothing; a failed save is an error.
const store = collectStore(COLLECT_STORE);
function mapEntry(id) {
  // An id goes into collect API paths: letters, digits, _ and - only (idSegment),
  // and only one this store holds (never an inherited key such as "__proto__").
  const maps = store.load().maps;
  const m = Object.hasOwn(maps, idSegment(id, "id")) ? maps[id] : undefined;
  if (!m) throw new Error(`map ${id} is not registered. Create it online at collect.bharatlas.com, then register_map with its share link.`);
  return m;
}
function tokenFor(id, need) {
  const m = mapEntry(id);
  if (need && !atLeastScope(m.scope, need)) {
    throw new Error(`this needs the ${need} link for map ${id}; you registered the ${m.scope} link. Register the ${need} link to do this.`);
  }
  return m.token;
}
// ---- collect: HTTP (GET/POST/PATCH with auth headers): request() above ------
function collectApi(method, path, { token, apiKey, body, idempotent } = {}) {
  const headers = {};
  if (token) headers.authorization = `Bearer ${token}`;
  if (apiKey) headers["x-api-key"] = apiKey;
  return request(method, COLLECT_API + path, { headers, body, idempotent });
}

// What the agent last read here (this session): sent back so a write on a point
// or settings changed since is refused, not applied unseen.
const seen = lastRead();

async function handleTool(name, args) {
  try {
    return await runTool(name, args);
  } catch (e) {
    throw explainConflict(name, e, args);
  }
}

async function runTool(name, args) {
  // --- read tools (read-tools.js) ---
  if (isReadTool(name)) {
    if (POINT_PROFILE_TOOLS.has(name) && !POINT_PROFILES) throw new Error(`Unknown tool: ${name}`);
    const req = readToolRequest(name, args);
    return shapeReadResult(name, await callApi(req.path, req.params), args);
  }
  switch (name) {
    // --- the user's feedback on a layer, at their word ---
    case FEEDBACK_TOOL.name: {
      const { path, body } = feedbackRequest(args);
      return request("POST", SITE + path, { body });
    }

    // --- collect (authoring) ---
    case "register_map": {
      const { id, token, scope, link } = parseShareLink(args.link);
      let name;
      try {
        const meta = await collectApi("GET", `/collections/${id}`, { token });
        name = meta.name || meta.data?.name;
      } catch { /* metadata is best-effort; still register */ }
      store.remember(id, { token, scope, link, name, at: new Date().toISOString() });
      const can = scope === "admin"
        ? "moderate, edit, import and publish"
        : scope === "edit"
          ? "read and export (add points in the browser via the collect link)"
          : "read and export published points";
      return { id, scope, name, note: `Registered the ${scope} link for "${name || id}". You can now ${can}.` };
    }

    case "list_my_maps":
      return Object.entries(store.load().maps).map(([id, m]) => ({ id, name: m.name, scope: m.scope, at: m.at }));

    case "get_map": {
      const m = mapEntry(args.id);
      const meta = await collectApi("GET", `/collections/${args.id}`, { token: m.token });
      seen.rememberSettings(args.id, meta.settings_rev);
      return { ...meta, open_in_collect: m.link };
    }

    case "get_records": {
      const m = mapEntry(args.id);
      const qs = args.status ? `?status=${encodeURIComponent(args.status)}` : "";
      const fc = await collectApi("GET", `/collections/${args.id}/records${qs}`, { token: m.token });
      seen.rememberRecords(fc);
      return fc;
    }

    case "moderate_record": {
      const path = `/records/${idSegment(args.record_id, "record_id")}/moderate`;
      const rev = args.rev ?? seen.recordRev(args.record_id); // none read: moderated as it is now
      const r = await collectApi("POST", path, { token: tokenFor(args.id, "admin"), body: { status: args.status, reason: args.reason, rev } });
      seen.rememberRecord(args.record_id, r.rev);
      return r;
    }

    case "import_points": {
      const records = withClientIds(Array.isArray(args.records) ? args.records : [], args.client_id_field);
      const res = await collectApi("POST", `/collections/${args.id}/import`, {
        token: tokenFor(args.id, "admin"),
        body: { records, source: args.source, rights_confirmed: !!args.rights_confirmed },
      });
      return { summary: importSummary(res, records.filter((r) => r?.client_id === undefined).length), ...res };
    }

    case "edit_map": {
      const { id, base_rev, ...patch } = args;
      const token = tokenFor(id, "admin"); // checks the id first
      // The settings as the agent last read them (get_map, or its own last save); never read: read now.
      const base = base_rev ?? seen.settingsRev(id) ?? (await collectApi("GET", `/collections/${id}`, { token })).settings_rev;
      const r = await collectApi("PATCH", `/collections/${id}`, { token, body: { ...patch, base_rev: base } });
      seen.rememberSettings(id, r.settings_rev);
      return r;
    }

    case "publish":
      return publishAnswer(await collectApi("POST", `/collections/${args.id}/publish`, { token: tokenFor(args.id, "admin") }));

    case "create_map": {
      if (!COLLECT_API_KEY) {
        throw new Error("create_map needs COLLECT_API_KEY (request-only). Most maps are created online at collect.bharatlas.com; do that, then register_map with the share link.");
      }
      const { body, licenceNote } = createMapBody(args);
      // One key per call: its retry returns the map the first try made, never a second map.
      // The key is a credential for that map's links: never logged or returned.
      const r = await collectApi("POST", "/collections", { apiKey: COLLECT_API_KEY, body: { ...body, client_key: newClientKey() }, idempotent: true });
      const adminLink = r.links?.admin;
      // The map exists now, so a failed save still answers with its links, and says
      // plainly that the admin link was not kept.
      let saved = "Admin link registered locally.";
      try {
        const p = parseShareLink(adminLink);
        store.remember(p.id, { token: p.token, scope: p.scope, link: p.link, name: args.name, at: new Date().toISOString() });
      } catch (e) {
        saved = `The admin link was NOT saved locally (${e.message}). Keep links.admin safe: it is the only way to manage this map; register_map it once the store is fixed.`;
      }
      return { id: r.id, links: r.links, license: body.license,
        note: `Share links.collect with contributors. ${saved} ${licenceNote}` };
    }

    default:
      throw new Error(`Unknown tool: ${name}`);
  }
}

const server = new Server(
  { name: "bharatlas-mcp", version: VERSION },
  { capabilities: { tools: {} }, instructions: SERVER_INSTRUCTIONS },
);

server.setRequestHandler(ListToolsRequestSchema, async () => ({
  tools: TOOLS,
}));

server.setRequestHandler(CallToolRequestSchema, async (request) => {
  const { name, arguments: args } = request.params;
  try {
    const result = await handleTool(name, args || {});
    return {
      content: [{ type: "text", text: resultText(result) }],
    };
  } catch (error) {
    return {
      content: [{ type: "text", text: JSON.stringify({ error: error.message, ...(error instanceof ToolError ? error.details : {}) }) }],
      isError: true,
    };
  }
});

const transport = new StdioServerTransport();
await server.connect(transport);
