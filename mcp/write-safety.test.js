// The collect writes send what the API needs to refuse a racy write (PRs #459-#462):
// moderate_record a point's rev, edit_map the settings_rev, create_map a client_key,
// and each 409 comes back to the agent as a plain explanation, never a silent retry.
import { test } from "node:test";
import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { callTools, tmp, fakeApi } from "./tool-session.test-helper.js";
import { newClientKey, isNetworkFailure, sendRetryingOnce, publishAnswer } from "./collect-writes.js";

const LINK = "https://collect.bharatlas.com/c/abc123/admin#adm_0123456789abcdef";
const point = (id, rev) => ({ type: "Feature", id, geometry: { type: "Point", coordinates: [77.6, 12.9] }, properties: { name: "Tree", _rev: rev, _status: "pending" } });

/** A store holding the admin link for map abc123, and the env pointing at `api`. */
function envFor(api, extra = {}) {
  const store = join(tmp(), "store.json");
  writeFileSync(store, JSON.stringify({ maps: { abc123: { token: "adm_0123456789abcdef", scope: "admin", link: LINK } } }));
  return { COLLECT_MCP_STORE: store, COLLECT_API: api.url, ...extra };
}
const parse = (r) => JSON.parse(r.content[0].text);

// ---- pure helpers -----------------------------------------------------------

test("newClientKey fits the API's client_key (16-64 of [A-Za-z0-9_-]) and differs each time", () => {
  const a = newClientKey(), b = newClientKey();
  assert.match(a, /^[A-Za-z0-9_-]{16,64}$/);
  assert.notEqual(a, b);
});

test("isNetworkFailure: fetch's TypeError and timeouts, not other errors", () => {
  assert.equal(isNetworkFailure(new TypeError("fetch failed")), true);
  assert.equal(isNetworkFailure(Object.assign(new Error("t"), { name: "TimeoutError" })), true);
  assert.equal(isNetworkFailure(new Error("HTTP 400")), false);
});

test("sendRetryingOnce: one more try after a network failure or a 502/503, never more", async () => {
  let n = 0;
  const flaky = async () => { n++; throw new TypeError("fetch failed"); };
  await assert.rejects(sendRetryingOnce(flaky, { delayMs: 0 }), /fetch failed/);
  assert.equal(n, 2);
  n = 0;
  const res = await sendRetryingOnce(async () => ({ status: ++n === 1 ? 503 : 200 }), { delayMs: 0 });
  assert.equal(res.status, 200);
  n = 0;
  await sendRetryingOnce(async () => { n++; return { status: 409 }; }, { delayMs: 0 });
  assert.equal(n, 1, "a refusal is not retried");
});

test("publishAnswer: an unchanged repeat says nothing new was published, a new one is left as is", () => {
  const fresh = { version: 2, status: "pending", admin_token: "adm_new" };
  assert.deepEqual(publishAnswer(fresh), fresh);
  const r = publishAnswer({ version: 1, status: "pending", unchanged: true, submission_id: "s1", admin_token: "adm_again" });
  assert.equal(r.admin_token, "adm_again");
  assert.match(r.note, /nothing was published again/i);
  assert.match(r.note, /admin_token/);
});

// ---- moderate_record ---------------------------------------------------------

test("moderate_record sends the rev get_records last showed for that point", async () => {
  const api = await fakeApi(({ path }) => path.endsWith("/records?status=pending")
    ? [200, { type: "FeatureCollection", features: [point("r1", 3)], next: null }]
    : [200, { id: "r1", status: "published", rev: 3 }]);
  try {
    await callTools(envFor(api), [
      ["get_records", { id: "abc123", status: "pending" }],
      ["moderate_record", { id: "abc123", record_id: "r1", status: "published" }],
    ]);
    assert.deepEqual(api.seen[1].body, { status: "published", rev: 3 });
  } finally { api.close(); }
});

test("moderate_record: an explicit rev wins over the one last read", async () => {
  const api = await fakeApi(() => [200, { id: "r1", status: "rejected", rev: 5 }]);
  try {
    await callTools(envFor(api), [["moderate_record", { id: "abc123", record_id: "r1", status: "rejected", rev: 5, reason: "dup" }]]);
    assert.deepEqual(api.seen[0].body, { status: "rejected", reason: "dup", rev: 5 });
  } finally { api.close(); }
});

test("moderate_record on a point changed since: says so with the current version, and does not retry", async () => {
  const api = await fakeApi(() => [409, { error: "This point changed since you opened it. Reload to see the new version.", record: point("r1", 4) }]);
  try {
    const [r] = await callTools(envFor(api), [["moderate_record", { id: "abc123", record_id: "r1", status: "published", rev: 3 }]]);
    assert.equal(r.isError, true);
    const out = parse(r);
    assert.match(out.error, /changed since you read it/);
    assert.match(out.error, /rev 4/);
    assert.equal(out.current_rev, 4);
    assert.equal(out.current.id, "r1");
    assert.equal(api.seen.length, 1, "sent once");
  } finally { api.close(); }
});

// ---- edit_map ------------------------------------------------------------------

test("edit_map sends the settings_rev get_map read, then the one its own save returned", async () => {
  const api = await fakeApi(({ method }) => method === "GET"
    ? [200, { id: "abc123", name: "Trees", settings_rev: "rev-a" }]
    : [200, { ok: true, settings_rev: api.seen.length === 2 ? "rev-b" : "rev-c" }]);
  try {
    await callTools(envFor(api), [
      ["get_map", { id: "abc123" }],
      ["edit_map", { id: "abc123", name: "Street trees" }],
      ["edit_map", { id: "abc123", purpose: "Count them" }],
    ]);
    assert.deepEqual(api.seen[1].body, { name: "Street trees", base_rev: "rev-a" });
    assert.deepEqual(api.seen[2].body, { purpose: "Count them", base_rev: "rev-b" });
  } finally { api.close(); }
});

test("edit_map with no settings read yet reads them first; an explicit base_rev is sent as given", async () => {
  const api = await fakeApi(({ method }) => method === "GET" ? [200, { id: "abc123", settings_rev: "rev-now" }] : [200, { ok: true, settings_rev: "x" }]);
  try {
    await callTools(envFor(api), [["edit_map", { id: "abc123", name: "A" }]]);
    assert.equal(api.seen[0].method, "GET");
    assert.deepEqual(api.seen[1].body, { name: "A", base_rev: "rev-now" });
    await callTools(envFor(api), [["edit_map", { id: "abc123", name: "B", base_rev: "rev-mine" }]]);
    assert.deepEqual(api.seen[2], { method: "PATCH", path: "/collections/abc123", body: { name: "B", base_rev: "rev-mine" } });
  } finally { api.close(); }
});

test("edit_map on settings changed meanwhile: says to re-read with get_map and re-apply", async () => {
  const api = await fakeApi(() => [409, { error: "The map settings changed since you opened them (saved on another tab or device). Reload to see them, then save again." }]);
  try {
    const [r] = await callTools(envFor(api), [["edit_map", { id: "abc123", name: "A", base_rev: "old" }]]);
    assert.equal(r.isError, true);
    const out = parse(r);
    assert.match(out.error, /changed since you read them/);
    assert.match(out.error, /get_map/);
    assert.equal(api.seen.length, 1);
  } finally { api.close(); }
});

// ---- create_map ------------------------------------------------------------------

const MAP = { name: "Trees", purpose: "Street trees", geometry: ["point"], fields: [{ key: "name", label: "Name", type: "text" }] };

test("create_map sends a client_key, retries once with the SAME key after a dropped connection, and never shows the key", async () => {
  const api = await fakeApi((_req, _body, n) => n === 1 ? "drop" : [200, { id: "abc123", links: { admin: LINK } }]);
  try {
    const [r] = await callTools(envFor(api, { COLLECT_API_KEY: "key_test" }), [["create_map", MAP]]);
    assert.equal(r.isError, undefined, r.content[0].text);
    assert.equal(api.seen.length, 2);
    const key = api.seen[0].body.client_key;
    assert.match(key, /^[A-Za-z0-9_-]{16,64}$/);
    assert.equal(api.seen[1].body.client_key, key);
    assert.ok(!r.content[0].text.includes(key), "the key is not in the answer");
  } finally { api.close(); }
});

test("create_map: each call has its own client_key", async () => {
  const api = await fakeApi(() => [200, { id: "abc123", links: { admin: LINK } }]);
  try {
    await callTools(envFor(api, { COLLECT_API_KEY: "key_test" }), [["create_map", MAP], ["create_map", MAP]]);
    assert.notEqual(api.seen[0].body.client_key, api.seen[1].body.client_key);
  } finally { api.close(); }
});

// ---- publish ------------------------------------------------------------------------

test("publish repeated with nothing new: 200 unchanged, says nothing new was published, gives the new admin token", async () => {
  const api = await fakeApi(() => [200, { version: 1, submission_id: "s1", status: "pending", unchanged: true, message: "Nothing new since v1", admin_token: "adm_again" }]);
  try {
    const [r] = await callTools(envFor(api), [["publish", { id: "abc123" }]]);
    const out = parse(r);
    assert.equal(out.unchanged, true);
    assert.equal(out.admin_token, "adm_again");
    assert.match(out.note, /nothing was published again/i);
  } finally { api.close(); }
});

test("publish while another publish of the map runs: says wait and call publish again", async () => {
  const api = await fakeApi(() => [409, { error: "Already publishing this map. Try again in a moment.", attempt_id: "att_1" }]);
  try {
    const [r] = await callTools(envFor(api), [["publish", { id: "abc123" }]]);
    assert.equal(r.isError, true);
    const out = parse(r);
    assert.match(out.error, /already being published/i);
    assert.match(out.error, /call publish again/);
    assert.equal(out.attempt_id, "att_1");
    assert.equal(api.seen.length, 1);
  } finally { api.close(); }
});

test("publish with nothing approved keeps the server's own reason", async () => {
  const api = await fakeApi(() => [409, { error: "nothing approved to publish yet" }]);
  try {
    const [r] = await callTools(envFor(api), [["publish", { id: "abc123" }]]);
    assert.match(parse(r).error, /nothing approved to publish yet/);
  } finally { api.close(); }
});
