// Sends the offline capture queue (outbox.ts) from the page: Turnstile needs a
// real page, so this can't run in the service worker. It runs when a point is
// saved, when collect opens and when the signal comes back.
import { api, LINK_OFF_REASON } from './api';
import { recordUrl } from './map-path';
import { turnstileToken } from './turnstile';
import { rememberRecord } from './maps-store';
import { flush, idbOutbox, newClientId, sendBody, uploadPhotos, forgetUploads, photosMissing, type QueuedPoint, type QueuedPhoto, type SendResult, type FlushResult, type UploadResult } from './outbox';

export const OUTBOX_CHANGED = 'collect:outbox-changed';
/** What changed: points the server now has (with their edit links), ones it
 *  refused for good (kept on the phone with the reason), or ones discarded. */
export interface OutboxChange {
  sent: { client_id: string; link: string }[];
  refused: { client_id: string; error: string }[];
  discarded: string[];
}
const changed = (detail: Partial<OutboxChange> = {}): void =>
  void window.dispatchEvent(new CustomEvent<OutboxChange>(OUTBOX_CHANGED, { detail: { sent: [], refused: [], discarded: [], ...detail } }));

/** One photo to the map (raw JPEG; where and when it was taken in a header). */
export async function uploadPhoto(collectionId: string, token: string, photo: Pick<QueuedPhoto, 'client_id' | 'bytes' | 'meta'>): Promise<UploadResult> {
  try {
    const res = await api(`/collections/${collectionId}/photos`, token, {
      method: 'POST',
      headers: { 'content-type': 'image/jpeg', 'x-client-id': photo.client_id, 'x-photo-meta': JSON.stringify(photo.meta) },
      body: photo.bytes,
    });
    const body = (await res.json().catch(() => ({}))) as { id?: string; error?: string };
    if (res.ok && body.id) return { ok: true, id: body.id };
    return { ok: false, status: res.status, error: res.status === 401 ? LINK_OFF_REASON : body.error || `HTTP ${res.status}` };
  } catch {
    return { ok: false, status: 0, error: 'no connection' };
  }
}

async function send(p: QueuedPoint, again = true): Promise<SendResult> {
  const r = await sendOnce(p);
  if (!r.ok && again && photosMissing(r) && p.photos?.length) {
    const fresh = forgetUploads(p);
    await idbOutbox.put(fresh);
    return send(fresh, false);
  }
  return r;
}

async function sendOnce(p: QueuedPoint): Promise<SendResult> {
  // Photos first, so the point arrives with them; each is uploaded once.
  const up = await uploadPhotos(p, idbOutbox, (pt, photo) => uploadPhoto(pt.collection_id, pt.token, photo));
  if (!up.ok) return up;
  try {
    const turnstile_token = await turnstileToken();
    const res = await api(`/collections/${p.collection_id}/records`, p.token, {
      method: 'POST',
      body: sendBody(p, turnstile_token),
    });
    const body = (await res.json().catch(() => ({}))) as { id?: string; status?: string; edit_token?: string; error?: string };
    if (res.ok && body.id && body.edit_token) return { ok: true, id: body.id, status: body.status ?? '', edit_token: body.edit_token };
    // 401 here means the collect link stopped working, usually because the map's owner turned it off.
    const error = res.status === 401 ? LINK_OFF_REASON : body.error || `HTTP ${res.status}`;
    return { ok: false, status: res.status, error };
  } catch {
    return { ok: false, status: 0, error: 'no connection' };
  }
}

export const editLink = (collectionId: string, recordId: string, editToken: string): string =>
  recordUrl(location.origin, collectionId, recordId, editToken);

/** One run of the queue: each sent point's edit link joins "Your additions". */
async function sendOnceAll(): Promise<FlushResult> {
  const r = await flush(idbOutbox, send);
  const sent = r.sent.map(({ point, result }) => {
    const link = editLink(point.collection_id, result.id, result.edit_token);
    rememberRecord(point.collection_id, point.map_name, { id: result.id, label: point.label, link });
    return { client_id: point.client_id, link };
  });
  changed({ sent, refused: r.refused.map(({ point, error }) => ({ client_id: point.client_id, error })) });
  return r;
}

// A run in progress, and the one run asked for while it goes: every save, the
// app opening and the signal returning during a run share that next run (it
// reads the queue afresh, so it has their points), instead of each queueing
// its own pass over a slow queue.
let running: Promise<FlushResult> | null = null;
let next: Promise<FlushResult> | null = null;

/** Sends what's waiting (oldest first). */
export function sendQueued(): Promise<FlushResult> {
  if (!running) {
    running = sendOnceAll().finally(() => { running = null; });
    return running;
  }
  next ??= running.catch(() => {}).then(() => { next = null; return sendQueued(); });
  return next;
}

/** A failed run of the queue (the store itself failing) is logged, never left
 *  unhandled: the points stay on the phone for the next try. */
export const sendInBackground = (): void =>
  void sendQueued().catch((e: Error | null) => console.error('collect outbox send failed', e?.message));

export type Saved = { state: 'waiting'; client_id: string } | { state: 'refused'; error: string };

/** Keeps a new point on the phone and answers at once; the queue (this point
 *  with any older ones, oldest first) is sent behind it, and what happens
 *  (sent, refused) comes as an OUTBOX_CHANGED event. Throws only when the
 *  phone will not keep the point. */
export async function savePoint(p: Omit<QueuedPoint, 'client_id' | 'created_at'>): Promise<Saved> {
  const point: QueuedPoint = { ...p, client_id: newClientId(), created_at: new Date().toISOString() };
  await idbOutbox.put(point);
  sendInBackground();
  return { state: 'waiting', client_id: point.client_id };
}

/** Points kept on this phone: one map's, or every map's. */
export async function queuedFor(collectionId?: string): Promise<QueuedPoint[]> {
  return (await idbOutbox.all()).filter((p) => !collectionId || p.collection_id === collectionId);
}

export async function discardQueued(clientId: string): Promise<void> {
  await idbOutbox.delete(clientId);
  changed({ discarded: [clientId] });
}

let watching = false;
/** Sends now and again whenever the signal comes back. */
export function sendWhenOnline(): void {
  sendInBackground();
  if (watching) return;
  watching = true;
  window.addEventListener('online', sendInBackground);
}
