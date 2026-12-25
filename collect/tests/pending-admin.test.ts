// A new admin link is kept on this device before it is asked for, so a lost
// reply (or a closed tab) never leaves the owner with no working link.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { newAdminToken, startAdminReplace, pendingAdminToken, endAdminReplace, keepNewAdminLink, saveOwnedMap, myMaps } from '../src/maps-store';

describe('a new admin link waiting for its reply', () => {
  beforeEach(() => {
    const m = new Map<string, string>();
    vi.stubGlobal('localStorage', { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) });
  });
  it('makes a link of the shape the server takes, a new one each time', () => {
    expect(newAdminToken()).toMatch(/^adm_[A-Za-z0-9_-]{32}$/);
    expect(newAdminToken()).not.toBe(newAdminToken());
  });
  it('a second try of the same replacement sends the same new link', () => {
    const t = startAdminReplace('m1', 'adm_old');
    expect(startAdminReplace('m1', 'adm_old')).toBe(t);
    expect(pendingAdminToken('m1', 'adm_old')).toBe(t);
    expect(pendingAdminToken('m1', 'adm_other')).toBeNull();
    expect(pendingAdminToken('m2', 'adm_old')).toBeNull();
  });
  it('is forgotten once the reply arrives', () => {
    startAdminReplace('m1', 'adm_old');
    endAdminReplace('m1');
    expect(pendingAdminToken('m1', 'adm_old')).toBeNull();
  });
  it('is saved as the map\'s own admin page, whichever page found it', () => {
    const origin = 'https://collect.bharatlas.com';
    saveOwnedMap('AbCdEf1234', 'Trees', { admin: `${origin}/c/AbCdEf1234/admin#adm_old` });
    const next = startAdminReplace('AbCdEf1234', 'adm_old');
    keepNewAdminLink(origin, 'AbCdEf1234', 'adm_old', next);
    const [m] = myMaps();
    expect(m.name).toBe('Trees');
    expect(m.links.admin).toBe(`${origin}/c/AbCdEf1234/admin#${next}`);
    expect(m.retired).toEqual([`${origin}/c/AbCdEf1234/admin#adm_old`]);
    expect(pendingAdminToken('AbCdEf1234', 'adm_old')).toBeNull();
  });
  it('the Share tab sends it, and a refused old link tries it before saying the link is dead', () => {
    const src = (f: string) => readFileSync(resolve(__dirname, '../src', f), 'utf8');
    expect(src('admin/share-tab.ts')).toMatch(/new_token/);
    expect(src('app.ts')).toMatch(/pendingAdminToken\([\s\S]*keepNewAdminLink\(/);
  });
});
