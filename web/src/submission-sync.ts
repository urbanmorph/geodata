// "Your submissions" on all your devices: the admin links bharatlas keeps in this
// browser (my-submissions.ts) are the only way to manage a published layer, so
// losing the browser's storage used to lose them. This syncs them, end to end
// encrypted, through the same keyring service as collect (shared/keyring.ts):
// its own blob, derived from the same secret with its own label, so one
// passkey unlocks both apps and neither can overwrite the other's copy.
//
// Turning it off here deletes only bharatlas's copy, never the passkey's stored
// secret, which collect's sync may still use.
import { keyringHttp, type KeyringServer } from '../../shared/keyring';
import { createKeyringSync, listCodec } from '../../shared/keyring-sync';
import { createPasskeyPrf, passkeyPrf } from '../../shared/passkey';
import { listSubmissions, saveSubmission, type StoredSubmission } from './my-submissions';

export type { SyncState } from '../../shared/keyring-sync';

export const SUBMISSIONS_LABEL = 'bharatlas-submissions';
const STATE_KEY = 'bharatlas:keyring';

/** Both devices' links, each once (same id, same link), newest first. */
export function mergeSubmissions(a: StoredSubmission[], b: StoredSubmission[]): StoredSubmission[] {
  const byId = new Map<string, StoredSubmission>();
  for (const s of [...a, ...b]) if (!byId.has(s.id)) byId.set(s.id, s);
  return [...byId.values()].sort((x, y) => y.created_at - x.created_at);
}

export interface SubmissionSyncDeps {
  api: KeyringServer;
  storage: Storage;
  /** The passkey's PRF bytes: a new passkey, or an existing one (shows the OS sheet). */
  passkey: { create(): Promise<Uint8Array>; get(): Promise<Uint8Array> };
}

export function createSubmissionSync({ api, storage, passkey }: SubmissionSyncDeps) {
  const list = () => listSubmissions(storage);
  const sync = createKeyringSync({
    label: SUBMISSIONS_LABEL, storageKey: STATE_KEY, storage, api, passkey, list,
    codec: listCodec('submissions', mergeSubmissions),
    apply: (subs) => { for (const s of subs) saveSubmission(s, storage); },
  });
  return {
    ...sync,
    list,
    /** Keep a new submission's link here (and in the synced copy at the next sync). */
    saveLocal: (s: StoredSubmission) => saveSubmission(s, storage),
  };
}

/** collect's keyring API; a local build can point it at a local collect (VITE_COLLECT_API). */
const COLLECT_API = (import.meta.env.VITE_COLLECT_API || 'https://collect.bharatlas.com/api/collect/v1').replace(/\/$/, '');

/** The browser's sync, with the real server and passkeys. */
export const submissionSync = () =>
  createSubmissionSync({ api: keyringHttp(COLLECT_API), storage: localStorage, passkey: { create: createPasskeyPrf, get: passkeyPrf } });
