import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync, readFileSync, readdirSync, statSync, chmodSync, mkdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { collectStore } from "./collect-store.js";

const tmp = () => mkdtempSync(join(tmpdir(), "bharatlas-store-"));
const ADMIN = { token: "adm_x", scope: "admin", link: "https://collect.bharatlas.com/c/a#adm_x" };

test("a missing store is empty, and the first save creates it owner-only", () => {
  const file = join(tmp(), "store.json");
  const s = collectStore(file);
  assert.deepEqual(s.load(), { maps: {} });
  s.remember("a", ADMIN);
  assert.deepEqual(JSON.parse(readFileSync(file, "utf8")).maps.a, ADMIN);
  assert.equal(statSync(file).mode & 0o777, 0o600);
});

test("remember merges into the saved maps", () => {
  const file = join(tmp(), "store.json");
  const s = collectStore(file);
  s.remember("a", ADMIN);
  s.remember("b", { token: "viw_y", scope: "view" });
  s.remember("a", { name: "Trees" });
  const maps = s.load().maps;
  assert.deepEqual(Object.keys(maps).sort(), ["a", "b"]);
  assert.equal(maps.a.token, "adm_x");
  assert.equal(maps.a.name, "Trees");
});

for (const [what, text] of [["unparsable", "{ not json"], ["not a store", "[1,2]"], ["maps not an object", '{"maps": 3}']]) {
  test(`a store that is ${what} is refused, by name, and never overwritten`, () => {
    const file = join(tmp(), "store.json");
    writeFileSync(file, text);
    const s = collectStore(file);
    assert.throws(() => s.load(), (e) => e.message.includes(file) && /could not read/i.test(e.message));
    assert.throws(() => s.remember("a", ADMIN), (e) => e.message.includes(file));
    assert.equal(readFileSync(file, "utf8"), text);
  });
}

test("a store with no maps key is read as empty and keeps its other keys", () => {
  const file = join(tmp(), "store.json");
  writeFileSync(file, '{"note":"mine"}');
  const s = collectStore(file);
  assert.deepEqual(s.load().maps, {});
  s.remember("a", ADMIN);
  const saved = JSON.parse(readFileSync(file, "utf8"));
  assert.equal(saved.note, "mine");
  assert.equal(saved.maps.a.token, "adm_x");
});

test("a write that fails throws (naming the file) and leaves the old store and no temp file", { skip: process.getuid?.() === 0 }, () => {
  const dir = tmp();
  const file = join(dir, "store.json");
  const s = collectStore(file);
  s.remember("a", ADMIN);
  const before = readFileSync(file, "utf8");
  chmodSync(dir, 0o500); // no new files in the directory
  try {
    assert.throws(() => s.remember("b", { token: "viw_y", scope: "view" }), (e) => e.message.includes(file));
  } finally { chmodSync(dir, 0o700); }
  assert.equal(readFileSync(file, "utf8"), before);
  assert.deepEqual(readdirSync(dir), ["store.json"]);
});

test("a write that fails at rename removes its temp file", () => {
  const dir = tmp();
  const file = join(dir, "store.json");
  mkdirSync(file); // a directory where the file should be: rename fails
  mkdirSync(join(file, "x")); // non-empty, so rename cannot replace it
  const s = collectStore(file);
  assert.throws(() => s.remember("a", ADMIN), (e) => e.message.includes(file));
  assert.deepEqual(readdirSync(dir), ["store.json"]);
  rmSync(file, { recursive: true });
});

test("the save replaces the file in one step (temp file + rename), tightening an old 0644 file", () => {
  const dir = tmp();
  const file = join(dir, "store.json");
  writeFileSync(file, '{"maps":{}}', { mode: 0o644 });
  const inodeBefore = statSync(file).ino;
  collectStore(file).remember("a", ADMIN);
  assert.notEqual(statSync(file).ino, inodeBefore, "a new file was renamed into place");
  assert.equal(statSync(file).mode & 0o777, 0o600);
  assert.deepEqual(readdirSync(dir), ["store.json"]);
});
