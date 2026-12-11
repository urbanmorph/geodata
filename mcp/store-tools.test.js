// The server end to end (stdio), on the local store: a store it cannot read is
// refused and kept, and a save that fails is reported, never "Registered".
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { mkdtempSync, writeFileSync, readFileSync, chmodSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const SERVER = new URL("./index.js", import.meta.url).pathname;
const LINK = "https://collect.bharatlas.com/c/abc123/admin#adm_0123456789abcdef";

/** Calls one tool on a fresh server with `env`, and returns its result. */
async function callTool(env, name, args) {
  const child = spawn(process.execPath, [SERVER], { env: { ...process.env, ...env }, stdio: ["pipe", "pipe", "inherit"] });
  const send = (m) => child.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...m }) + "\n");
  const replies = new Map();
  let buf = "";
  const waiters = new Map();
  child.stdout.on("data", (d) => {
    buf += d;
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const msg = JSON.parse(buf.slice(0, i));
      buf = buf.slice(i + 1);
      if (msg.id !== undefined) { replies.set(msg.id, msg); waiters.get(msg.id)?.(msg); }
    }
  });
  const reply = (id) => replies.get(id) ?? new Promise((r) => waiters.set(id, r));
  try {
    send({ id: 1, method: "initialize", params: { protocolVersion: "2024-11-05", capabilities: {}, clientInfo: { name: "test", version: "0" } } });
    await reply(1);
    send({ method: "notifications/initialized" });
    send({ id: 2, method: "tools/call", params: { name, arguments: args } });
    return (await reply(2)).result;
  } finally { child.kill(); }
}

const env = (store, extra = {}) => ({ COLLECT_MCP_STORE: store, COLLECT_API: "http://127.0.0.1:9/api", ...extra });
const tmp = () => mkdtempSync(join(tmpdir(), "bharatlas-mcp-"));

test("register_map with an unreadable store refuses, names the file, and keeps it", async () => {
  const store = join(tmp(), "store.json");
  writeFileSync(store, '{"maps": {"old": {"token": "adm_keep"');
  const r = await callTool(env(store), "register_map", { link: LINK });
  assert.equal(r.isError, true);
  assert.match(r.content[0].text, /could not read/);
  assert.ok(r.content[0].text.includes(store));
  assert.equal(readFileSync(store, "utf8"), '{"maps": {"old": {"token": "adm_keep"');
});

test("list_my_maps with an unreadable store is an error, not an empty list", async () => {
  const store = join(tmp(), "store.json");
  writeFileSync(store, "not json");
  const r = await callTool(env(store), "list_my_maps", {});
  assert.equal(r.isError, true);
});

test("register_map whose save fails reports the failure, not Registered", { skip: process.getuid?.() === 0 }, async () => {
  const dir = tmp();
  const store = join(dir, "store.json");
  chmodSync(dir, 0o500);
  try {
    const r = await callTool(env(store), "register_map", { link: LINK });
    assert.equal(r.isError, true);
    assert.doesNotMatch(r.content[0].text, /Registered/);
    assert.match(r.content[0].text, /could not save/);
  } finally { chmodSync(dir, 0o700); }
  assert.equal(existsSync(store), false);
});

test("register_map saves the link and says Registered", async () => {
  const store = join(tmp(), "store.json");
  const r = await callTool(env(store), "register_map", { link: LINK });
  assert.equal(r.isError, undefined);
  assert.match(r.content[0].text, /Registered the admin link/);
  assert.equal(JSON.parse(readFileSync(store, "utf8")).maps.abc123.token, "adm_0123456789abcdef");
});

test("create_map whose save fails still returns the links and says the admin link was not saved", { skip: process.getuid?.() === 0 }, async () => {
  const api = createServer((req, res) => {
    res.setHeader("content-type", "application/json");
    res.end(JSON.stringify({ id: "abc123", links: { admin: LINK, collect: "https://collect.bharatlas.com/c/abc123#edt_x" } }));
  });
  await new Promise((r) => api.listen(0, "127.0.0.1", r));
  const dir = tmp();
  chmodSync(dir, 0o500);
  try {
    const r = await callTool(env(join(dir, "store.json"), {
      COLLECT_API: `http://127.0.0.1:${api.address().port}/api`, COLLECT_API_KEY: "key_test",
    }), "create_map", { name: "Trees", purpose: "Street trees", fields: [{ key: "name", label: "Name", type: "text" }] });
    const text = r.content[0].text;
    assert.ok(text.includes(LINK), "the admin link is in the answer");
    assert.match(text, /NOT saved locally/);
    assert.doesNotMatch(text, /Admin link registered locally/);
  } finally { chmodSync(dir, 0o700); api.close(); }
});
