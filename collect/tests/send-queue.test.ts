// @vitest-environment happy-dom
// Saving a point never waits for the network: it is kept on the phone and Save
// answers at once, while the queue is sent behind it. What happens next (sent,
// still waiting, refused) reaches the page as an OUTBOX_CHANGED event.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import type { QueuedPoint, OutboxStore } from '../src/outbox';

const rows = new Map<string, QueuedPoint>();
const memory: OutboxStore = {
  all: async () => [...rows.values()].map((p) => ({ ...p })),
  put: async (p) => void rows.set(p.client_id, { ...p }),
  delete: async (id) => void rows.delete(id),
};
vi.mock('../src/outbox', async (orig) => ({ ...(await orig<typeof import('../src/outbox')>()), idbOutbox: memory }));
vi.mock('../src/maps-store', () => ({ rememberRecord: () => {} }));

const { savePoint, OUTBOX_CHANGED } = await import('../src/send-queue');
type Change = { sent: { client_id: string }[]; discarded: string[]; refused: { client_id: string; error: string }[] };

const newPoint = () => ({
  collection_id: 'map1', map_name: 'Ward trees', token: 'edt_x',
  geometry: { type: 'Point', coordinates: [77.59, 12.97] } as GeoJSON.Geometry,
  properties: { name: 'Neem' }, contributor: '', label: 'Neem', noun: 'point',
});
const nextChange = (): Promise<Change> =>
  new Promise((r) => window.addEventListener(OUTBOX_CHANGED, (e) => r((e as CustomEvent<Change>).detail), { once: true }));

beforeEach(() => rows.clear());
afterEach(() => vi.unstubAllGlobals());

describe('savePoint', () => {
  it('answers as soon as the point is on the phone, while the send is still on its way', async () => {
    let answer: ((r: Response) => void) | undefined;
    vi.stubGlobal('fetch', () => new Promise<Response>((r) => { answer = r; }));
    const changed = nextChange();
    const saved = await savePoint(newPoint());
    expect(saved.state).toBe('waiting');
    expect([...rows.keys()]).toEqual([saved.state === 'waiting' ? saved.client_id : '']);
    // The send finishes later and says so.
    await vi.waitFor(() => expect(answer).toBeDefined());
    answer!(new Response(JSON.stringify({ id: 'r1', status: 'published', edit_token: 'rec_1' })));
    const c = await changed;
    expect(c.sent.map((s) => s.client_id)).toEqual([saved.state === 'waiting' ? saved.client_id : '']);
    expect(rows.size).toBe(0);
  });

  it('a point the server refuses stays on the phone with its reason, and the page is told', async () => {
    vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ error: 'Name is required' }), { status: 400 }));
    const changed = nextChange();
    const saved = await savePoint(newPoint());
    const c = await changed;
    const id = saved.state === 'waiting' ? saved.client_id : '';
    expect(c.refused).toEqual([{ client_id: id, error: 'Name is required' }]);
    expect(rows.get(id)?.error).toBe('Name is required');
  });

  it('with no signal the point waits, and Save still answers at once', async () => {
    vi.stubGlobal('fetch', async () => { throw new TypeError('Failed to fetch'); });
    const changed = nextChange();
    const saved = await savePoint(newPoint());
    expect(saved.state).toBe('waiting');
    const c = await changed;
    expect(c.sent).toEqual([]);
    expect(c.refused).toEqual([]);
    expect(rows.size).toBe(1);
  });

  it('points saved while the queue is being sent share one follow-up run, each sent once', async () => {
    const posted: string[] = [];
    vi.stubGlobal('fetch', async (_u: string, init: RequestInit) => {
      await new Promise((r) => setTimeout(r, 5));
      const id = JSON.parse(String(init.body)).client_id as string;
      posted.push(id);
      return new Response(JSON.stringify({ id: `r_${id}`, status: 'published', edit_token: 'rec_1' }));
    });
    const reads = vi.spyOn(memory, 'all');
    const saved = await Promise.all([savePoint(newPoint()), savePoint(newPoint()), savePoint(newPoint()), savePoint(newPoint())]);
    await vi.waitFor(() => expect(rows.size).toBe(0));
    expect(posted.sort()).toEqual(saved.map((s) => (s.state === 'waiting' ? s.client_id : '')).sort());
    await new Promise((r) => setTimeout(r, 400)); // any run still to come has started and read
    expect(reads.mock.calls.length).toBeLessThanOrEqual(2);
    reads.mockRestore();
  });

  it('says why when the phone will not keep the point', async () => {
    const put = vi.spyOn(memory, 'put').mockRejectedValueOnce(new Error("couldn't keep it on this phone (storage refused)"));
    await expect(savePoint(newPoint())).rejects.toThrow(/storage refused/);
    put.mockRestore();
  });
});
