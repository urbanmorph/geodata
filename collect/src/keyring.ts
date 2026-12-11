// collect's side of the encrypted keyring ("Your maps"); the crypto, the sync
// loop and the server interface are shared with bharatlas (shared/keyring.ts).
import { mergeMaps, type SavedMap } from './maps-store';
import { syncDoc, type KeyringKeys, type KeyringApi } from '../../shared/keyring';
import { listCodec } from '../../shared/keyring-sync';

export { newSecret, deriveKeys, SyncGone, type KeyringKeys, type KeyringApi } from '../../shared/keyring';

export const mapsCodec = listCodec<SavedMap>('maps', mergeMaps);
export const { seal, unseal } = mapsCodec;

// Pull, merge with this device's list, push (shared/keyring.ts syncDoc). Merging
// is a union (links and records per map), so nothing either device saved is lost.
export async function syncNow(
  keys: KeyringKeys, local: SavedMap[], api: KeyringApi, opts: { joined?: boolean } = {},
): Promise<{ maps: SavedMap[]; updated_at: string }> {
  const out = await syncDoc(keys, local, api, mapsCodec, opts);
  return { maps: out.value, updated_at: out.updated_at };
}
