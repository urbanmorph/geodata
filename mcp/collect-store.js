// The local store of registered collect maps (~/.bharatlas-mcp.json by default):
// each map's share link and token, admin ones included. It is often the only
// copy of an admin link, so it is never reset, and every save is all or nothing.
import { readFileSync, writeFileSync, renameSync, unlinkSync, realpathSync } from "node:fs";
import { dirname, basename, join } from "node:path";
import { randomBytes } from "node:crypto";

const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** The store at `file`. load() and remember() throw, naming the file, rather than
 *  lose saved links: a file that cannot be read or parsed is refused (never
 *  treated as empty), and a failed save says so instead of passing silently. */
export function collectStore(file) {
  function load() {
    let text;
    try { text = readFileSync(file, "utf8"); } catch (e) {
      if (e.code === "ENOENT") return { maps: {} };
      throw unreadable(e.message);
    }
    let s;
    try { s = JSON.parse(text); } catch (e) { throw unreadable(e.message); }
    if (!isObject(s) || (s.maps !== undefined && !isObject(s.maps))) throw unreadable("it is not a store of maps");
    return { ...s, maps: s.maps ?? {} };
  }

  const unreadable = (why) => new Error(
    `could not read the saved collect maps in ${file} (${why}). It holds your share links, so it was left as it is: ` +
    `fix it, or move it aside to start a new one (the links in it are then no longer used).`);

  // Write a temp file beside the store (same filesystem), then rename it over the
  // store: a reader sees the old file or the new one, never half of one. A
  // symlinked store is written through to its target.
  function save(s) {
    let target = file;
    try { target = realpathSync(file); } catch { /* not there yet */ }
    const tmp = join(dirname(target), `.${basename(target)}.${process.pid}.${randomBytes(4).toString("hex")}.tmp`);
    try {
      writeFileSync(tmp, JSON.stringify(s, null, 2), { mode: 0o600, flag: "wx" });
      renameSync(tmp, target);
    } catch (e) {
      try { unlinkSync(tmp); } catch { /* never written */ }
      throw new Error(`could not save the collect maps to ${file}: ${e.message}`);
    }
  }

  function remember(id, entry) {
    const s = load();
    s.maps[id] = { ...s.maps[id], ...entry };
    save(s);
  }

  return { load, remember };
}
