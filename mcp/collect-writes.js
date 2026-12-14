// The collect writes that the API can refuse as racy (collect PRs #459-#462):
// moderate_record sends the point's rev as last read, edit_map the settings_rev,
// create_map a client_key (so one retry is safe), and every 409 is explained to
// the agent in plain words. Nothing here retries a refused write.
import { randomBytes } from "node:crypto";

/** An HTTP error from the API: its status and parsed body travel with the message. */
export class ApiError extends Error {
  constructor(status, body, message) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

/** An error the tool answers with: `details` go beside `error` in the reply. */
export class ToolError extends Error {
  constructor(message, details = {}) {
    super(message);
    this.details = details;
  }
}

/** What this server last read, per session: each point's rev (get_records,
 *  moderate_record) and each map's settings_rev (get_map, edit_map). */
export function lastRead() {
  const records = new Map();
  const settings = new Map();
  return {
    rememberRecords(fc) {
      for (const f of Array.isArray(fc?.features) ? fc.features : []) {
        if (f?.id !== undefined && Number.isInteger(f.properties?._rev)) records.set(String(f.id), f.properties._rev);
      }
    },
    rememberRecord(id, rev) { if (Number.isInteger(rev)) records.set(String(id), rev); },
    recordRev: (id) => records.get(String(id)),
    rememberSettings(id, rev) { if (typeof rev === "string") settings.set(id, rev); },
    settingsRev: (id) => settings.get(id),
  };
}

/** A random create key: 32 base64url characters (the API takes 16-64 of [A-Za-z0-9_-]). */
export const newClientKey = () => randomBytes(24).toString("base64url");

/** fetch rejects with a TypeError when the network fails, and a TimeoutError/AbortError on timeout. */
export const isNetworkFailure = (e) => e instanceof TypeError || e?.name === "TimeoutError" || e?.name === "AbortError";

const RESEND = new Set([502, 503]);

/** Sends an idempotent write once more after a network failure, a timeout or a 502/503; never twice. */
export async function sendRetryingOnce(send, { delayMs = 600 } = {}) {
  const again = async () => { await new Promise((r) => setTimeout(r, delayMs)); return send(); };
  let res;
  try { res = await send(); } catch (e) {
    if (!isNetworkFailure(e)) throw e;
    return again();
  }
  return RESEND.has(res.status) ? again() : res;
}

/** publish's answer: an unchanged repeat says plainly that nothing was sent again. */
export function publishAnswer(r) {
  if (!r?.unchanged) return r;
  return {
    ...r,
    note: `Nothing new since v${r.version}, so nothing was published again. This is the submission made then ` +
      `(status ${r.status}); admin_token is a new admin token for it.`,
  };
}

/** A 409 from a collect write, explained for the agent; any other error as it came. */
export function explainConflict(tool, e, args) {
  if (!(e instanceof ApiError) || e.status !== 409) return e;
  if (tool === "moderate_record" && e.body?.record) {
    const rev = e.body.record.properties?._rev;
    return new ToolError(
      `Point ${args.record_id} changed since you read it (it is now at rev ${rev}), so it was not moderated. ` +
      `Look at current, then call moderate_record again with rev ${rev} if it should still be ${args.status}.`,
      { changed: true, current_rev: rev, current: e.body.record });
  }
  if (tool === "edit_map") {
    return new ToolError(
      `Map ${args.id}'s settings changed since you read them (saved on another tab, device or agent), so nothing was saved. ` +
      "Call get_map to read them again, then re-apply your edit to what is there now.",
      { changed: true });
  }
  if (tool === "publish" && /already publishing/i.test(e.message)) {
    return new ToolError(
      "This map is already being published (perhaps by an earlier try of this call). Wait a moment, then call publish again: " +
      "if that publish went through, the answer says unchanged and gives its submission.",
      { busy: true, attempt_id: e.body?.attempt_id });
  }
  return e;
}
