// @vitest-environment happy-dom
// Saving a map is the only place its admin link is kept. When storage is full,
// the offline copies of maps give way; if it still can't be saved, the caller
// is told, so the page can show the link instead of saying it was saved.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { saveOwnedMap, myMaps } from '../src/maps-store';

const LINKS = { admin: 'https://collect.bharatlas.com/c/mapabc/admin#adm_1' };
// A stand-in for storage, so a test can say when it is full.
const store = new Map<string, string>();
let full = (_key: string): boolean => false;
vi.stubGlobal('localStorage', {
  get length() { return store.size; },
  key: (i: number) => [...store.keys()][i] ?? null,
  getItem: (k: string) => store.get(k) ?? null,
  removeItem: (k: string) => { store.delete(k); },
  setItem: (k: string, v: string) => {
    if (full(k)) throw new DOMException('full', 'QuotaExceededError');
    store.set(k, String(v));
  },
});
beforeEach(() => { store.clear(); full = () => false; });

describe('saveOwnedMap when storage is full', () => {
  it('drops offline copies of maps to make room, then saves', () => {
    localStorage.setItem('collect:records:other', 'x'.repeat(100));
    full = (k) => k === 'collect:maps' && store.has('collect:records:other');
    expect(saveOwnedMap('mapabc', 'Trees', LINKS)).toBe(true);
    expect(myMaps()[0].links).toEqual(LINKS);
    expect(localStorage.getItem('collect:records:other')).toBeNull();
  });
  it('says so when it still cannot save', () => {
    full = () => true;
    expect(saveOwnedMap('mapabc', 'Trees', LINKS)).toBe(false);
  });
});

import { rememberRecord } from '../src/maps-store';

describe('rememberRecord', () => {
  it("keeps a contributor's own edit link", () => {
    rememberRecord('mapabc', 'Trees', { id: 'rec001', label: 'Neem', link: 'https://collect.bharatlas.com/c/mapabc/r/rec001#rec_1' });
    expect(myMaps()[0].records?.map((r) => r.id)).toEqual(['rec001']);
  });
  it("doesn't add the owner's admin edits to Your additions", () => {
    rememberRecord('mapabc', 'Trees', { id: 'rec002', label: 'Peepal', link: 'https://collect.bharatlas.com/c/mapabc/r/rec002#adm_x' });
    expect(myMaps()).toEqual([]);
  });
});
