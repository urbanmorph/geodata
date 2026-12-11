// The device side of keyring sync, for collect ("Your maps", collect/src/syncing.ts)
// and bharatlas ("Your submissions", web/src/submission-sync.ts): the secret kept
// in this browser's storage, one sync round, turning on and off, and the passkey
// that carries the secret to a new device. The crypto and the server calls are in
// keyring.ts and passkey.ts.
import {
  deriveKeys, newSecret, sealJson, syncDoc, SyncGone, unsealJson,
  type KeyringCodec, type KeyringServer,
} from './keyring';
import { recoverSecret, storeWrappedSecret, type PasskeyHandle } from './passkey';

export interface SyncState { secret: string; synced_at?: string; passkey?: PasskeyHandle }

/** A list kept in its blob as {v: 1, <field>: [...]}; two copies combine with `merge`. */
export function listCodec<T>(field: string, merge: (remote: T[], local: T[]) => T[]): KeyringCodec<T[]> {
  return {
    seal: (encKey, value) => sealJson(encKey, { v: 1, [field]: value }),
    async unseal(encKey, blob) {
      const doc = await unsealJson<Record<string, unknown>>(encKey, blob);
      if (doc.v !== 1 || !Array.isArray(doc[field])) throw new Error('unknown keyring format');
      return doc[field] as T[];
    },
    merge,
  };
}

export interface KeyringSyncOptions<T> {
  /** The app's blob label (keyring.ts): one secret keeps a separate blob per app. */
  label: string;
  /** Where this browser keeps the secret. */
  storageKey: string;
  storage: Storage;
  api: KeyringServer;
  codec: KeyringCodec<T>;
  /** This device's list, and where the merged list goes. */
  list(): T;
  apply(value: T): void;
  /** The passkey's PRF bytes: a new passkey, or an existing one (shows the OS sheet). */
  passkey: { create(): Promise<Uint8Array>; get(): Promise<Uint8Array> };
  /** The passkey's stored secret belongs to this app: a passkey alone counts as joined
   *  (its copy always exists), and turning sync off deletes it too. bharatlas leaves
   *  it, as collect's sync may still use it. */
  ownsPasskey?: boolean;
}

export function createKeyringSync<T>(o: KeyringSyncOptions<T>) {
  const state = (): SyncState | null => {
    try { return JSON.parse(o.storage.getItem(o.storageKey) || 'null') as SyncState | null; } catch { return null; }
  };
  const saveState = (s: SyncState | null): void => {
    try { if (s) o.storage.setItem(o.storageKey, JSON.stringify(s)); else o.storage.removeItem(o.storageKey); } catch { /* best effort */ }
  };
  const keys = (st: SyncState) => deriveKeys(st.secret, o.label);
  const deleteBlob = (k: { id: string; writeKey: string }) => o.api.delete(k.id, k.writeKey);
  const dropPasskey = async (st: SyncState) => { if (o.ownsPasskey && st.passkey) await deleteBlob(st.passkey).catch(() => {}); };

  // One round: pull, merge, push, then keep the merged list here.
  async function syncNow(): Promise<void> {
    const st = state();
    if (!st) return;
    try {
      // Only a device that synced this copy before treats a missing copy as "turned
      // off". A passkey from the other app, used here the first time, finds none yet.
      const joined = !!st.synced_at || (!!o.ownsPasskey && !!st.passkey);
      const out = await syncDoc(await keys(st), o.list(), o.api, o.codec, { joined });
      o.apply(out.value);
      saveState({ ...st, synced_at: new Date().toISOString() });
    } catch (e) {
      if (e instanceof SyncGone) { // turned off elsewhere: stop here too
        await dropPasskey(st); // the passkey would only unlock a dead copy
        saveState(null);
      }
      throw e;
    }
  }

  async function turnOn(): Promise<void> {
    saveState({ secret: newSecret() });
    await syncNow();
  }

  async function addPasskey(): Promise<void> {
    const st = state();
    if (!st) throw new Error('turn on sync first');
    saveState({ ...st, passkey: await storeWrappedSecret(await o.passkey.create(), st.secret, o.api) });
  }

  return {
    state,
    syncNow,
    turnOn,
    addPasskey,
    /** Sync on and a passkey, in one step. A device already syncing keeps its copy
     *  and gains the passkey. If the passkey isn't made (cancelled, unsupported), a
     *  fresh setup is undone, so no device is left with a copy no passkey can open. */
    async setUp(): Promise<void> {
      const fresh = !state();
      if (fresh) await turnOn(); // create the copy first: a device with a passkey counts as joined
      try {
        await addPasskey();
      } catch (e) {
        if (fresh) {
          await deleteBlob(await keys(state()!)).catch(() => {});
          saveState(null);
        }
        throw e;
      }
    },
    /** Delete this app's copy on the server, then forget the secret here. Other
     *  devices learn on their next sync (410 / missing copy) and stop too. */
    async turnOff(): Promise<void> {
      const st = state();
      if (!st) return;
      await deleteBlob(await keys(st));
      await dropPasskey(st);
      saveState(null);
    },
    /** A new device: the passkey recovers the secret, and this device's list is
     *  merged in (a union), so nothing on it is lost. */
    async unlockWithPasskey(): Promise<void> {
      const found = await recoverSecret(await o.passkey.get(), o.api);
      if (!found) throw new Error('no synced copy for this passkey (it may have been turned off)');
      saveState({ secret: found.secret, passkey: found.handle });
      await syncNow();
    },
  };
}
