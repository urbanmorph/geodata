// Browser side of the opt-in keyring sync (see keyring.ts for the crypto).
// Holds the secret in localStorage on each device that joined, syncs on page
// load and shortly after any change to "Your maps", and turns off cleanly.
// The state, sync round, passkey and turn-off are shared with bharatlas's
// "Your submissions" (shared/keyring-sync.ts).
import { mapsCodec } from './keyring';
import { COLLECT_LABEL, keyringHttp } from '../../shared/keyring';
import { createKeyringSync, type SyncState } from '../../shared/keyring-sync';
import { myMaps, replaceMaps, MAPS_CHANGED } from './maps-store';
import { createPasskeyPrf, passkeyPrf } from './passkey';

export type { SyncState };
export { SyncGone } from './keyring';

let applying = false; // our own replaceMaps must not schedule another push

// Made on first use: localStorage is the browser's (and happy-dom's in tests).
let made: ReturnType<typeof make> | undefined;
const make = () => createKeyringSync({
  label: COLLECT_LABEL,
  storageKey: 'collect:keyring',
  storage: localStorage,
  api: keyringHttp('/api/collect/v1'),
  codec: mapsCodec,
  list: myMaps,
  apply: (maps) => { applying = true; try { replaceMaps(maps); } finally { applying = false; } },
  passkey: { create: () => createPasskeyPrf(), get: () => passkeyPrf() },
  // collect's copy always exists behind its passkey, and turning off removes the passkey's copy too.
  ownsPasskey: true,
});
const sync = () => (made ??= make());

export const syncState = (): SyncState | null => sync().state();
/** One round: pull, merge, push, then store the merged list locally. */
export const syncDevice = (): Promise<void> => sync().syncNow();
/** "Set up on this device": sync on and a passkey, in one step. */
export const setUpSync = (): Promise<void> => sync().setUp();
/** Turn off everywhere: delete the server copy and this device's passkey wrapper. */
export const turnOffSync = (): Promise<void> => sync().turnOff();
/** "I've set this up already": the passkey recovers the shared copy's secret and
 *  this device's maps are merged in, even if it had started a separate copy. */
export const unlockWithPasskey = (): Promise<void> => sync().unlockWithPasskey();

// Push local changes ~2s after they settle. Errors are quiet here; the landing
// shows sync status and retries on the next load.
export function startAutoSync(onError?: (e: Error) => void): void {
  let t: ReturnType<typeof setTimeout> | undefined;
  window.addEventListener(MAPS_CHANGED, () => {
    if (applying || !syncState()) return;
    clearTimeout(t);
    t = setTimeout(() => { syncDevice().catch((e: Error) => onError?.(e)); }, 2000);
  });
}
