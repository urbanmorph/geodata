// Test helper: the server end to end over stdio, against a fake collect API.
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const SERVER = new URL("./index.js", import.meta.url).pathname;

/** Calls each [name, args] in turn on ONE fresh server with `env`; returns their results. */
export async function callTools(env, calls) {
  const child = spawn(process.execPath, [SERVER], { env: { ...process.env, ...env }, stdio: ["pipe", "pipe", "inherit"] });
  const send = (m) => child.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...m }) + "\n");
  const replies = new Map();
  const waiters = new Map();
  let buf = "";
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
    const out = [];
    for (const [k, [name, args]] of calls.entries()) {
      send({ id: k + 2, method: "tools/call", params: { name, arguments: args } });
      out.push((await reply(k + 2)).result);
    }
    return out;
  } finally { child.kill(); }
}

/** Calls one tool on a fresh server with `env`, and returns its result. */
export const callTool = async (env, name, args) => (await callTools(env, [[name, args]]))[0];

export const tmp = () => mkdtempSync(join(tmpdir(), "bharatlas-mcp-"));

/** A fake collect API: `handle(req, body)` returns [status, json] (or "drop" to cut the
 *  connection). Every request is kept in `seen` as {method, path, body}. */
export async function fakeApi(handle) {
  const seen = [];
  const api = createServer((req, res) => {
    let text = "";
    req.on("data", (d) => { text += d; });
    req.on("end", () => {
      const body = text ? JSON.parse(text) : undefined;
      const path = req.url.replace(/^\/api/, "");
      seen.push({ method: req.method, path, body });
      const out = handle({ method: req.method, path }, body, seen.length);
      if (out === "drop") { req.socket.destroy(); return; }
      const [status, json] = out;
      res.writeHead(status, { "content-type": "application/json" });
      res.end(JSON.stringify(json));
    });
  });
  await new Promise((r) => api.listen(0, "127.0.0.1", r));
  return { url: `http://127.0.0.1:${api.address().port}/api`, seen, close: () => api.close() };
}
