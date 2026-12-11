// The npm package ships mcp/ alone, so its tool texts keep their own copies of
// the site's lists. These tests pin each copy to the shared list (audit
// 2026-12-12, Tier 3). Token prefixes: collect-links.test.js.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { READ_TOOLS } from "./read-tools.js";
import { DEFAULT_LICENCE } from "./create-map.js";
import { THEME_IDS } from "../shared/themes.mjs";
import { OPEN_LICENCES } from "../shared/licences.mjs";

// list_layers names the themes worth filtering by. Its text was reviewed for the
// ChatGPT plugin (read-tools.test.js pins it), so it leaves out these two on
// purpose; a new theme must be added to the text or to this list.
const LEFT_OUT_OF_LIST_LAYERS = ["culture", "other"];

test("list_layers' category text names the shared themes", () => {
  const text = READ_TOOLS.find((t) => t.name === "list_layers").inputSchema.properties.category.description;
  const named = text.replace(/^Filter by category: /, "").split(", ");
  for (const id of named) assert.ok(THEME_IDS.includes(id), `${id} is not a theme`);
  assert.deepEqual([...named, ...LEFT_OUT_OF_LIST_LAYERS].sort(), [...THEME_IDS].sort());
});

test("create_map's licence text names exactly the open licences, and the default is one", () => {
  const src = readFileSync(new URL("./index.js", import.meta.url), "utf8");
  const m = /open licence id \(([^)]+)\)/.exec(src);
  assert.ok(m, "create_map's licence description");
  assert.deepEqual(m[1].split(", "), OPEN_LICENCES.map((l) => l.id));
  assert.ok(OPEN_LICENCES.some((l) => l.id === DEFAULT_LICENCE));
});
