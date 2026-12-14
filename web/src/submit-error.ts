import { isTimeout, TIMEOUT_MESSAGE } from './util';

/** The message shown when /api/submit fails: the server's own words plus the
 *  attempt reference, so the contributor can tell us exactly which attempt. */
export function submitErrorText(status: number, body: { error?: string; attempt_id?: string }): string {
  const message = body.error || `The server returned an error (HTTP ${status}). Please try again.`;
  return body.attempt_id ? `${message} Reference: ${body.attempt_id}` : message;
}

/** A submit that never got an answer from the server (offline, blocked, or
 *  past submitTimeoutMs). A timed-out send may have been saved: its client_key
 *  makes the next send answer with that submission instead of a second one. */
export function submitNetworkErrorText(err: unknown): string {
  if (isTimeout(err)) return `${TIMEOUT_MESSAGE} Sending it again will not save it twice.`;
  return `Couldn't reach bharatlas (${(err as Error)?.message || 'no reply'}). Check your connection and try again.`;
}

/** /preview?url=… could not fetch the file it was given. */
export function urlFetchErrorText(err: unknown): string {
  return `Couldn't fetch that file (${(err as Error)?.message || 'no reply'}).`;
}

/** How long a submit may take: two minutes for the server, plus the upload at
 *  50 KB a second (a slow phone connection), so a 25 MB file gets about 11
 *  minutes. A stall still ends, where it used to spin for good. */
export function submitTimeoutMs(bytes: number): number {
  const upload = Number.isFinite(bytes) && bytes > 0 ? Math.ceil(bytes / 50) : 0;
  return 120_000 + upload;
}
