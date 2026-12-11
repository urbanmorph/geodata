// A token's prefix is its scope: adm_ admin, edt_ edit, viw_ view. One table
// (shared/token-scope.mjs) for web's token minting, the /preview paste-back,
// and collect (mcp/ keeps a copy pinned by mcp/collect-links.test.js).
import { describe, it, expect } from 'vitest';
import { TOKEN_PREFIX, scopeOfToken, atLeastScope } from '../../shared/token-scope.mjs';
import { generateToken, type Permission } from '../functions/lib/tokens';
import { parseAdminUrl } from '../src/paste-back';

describe('shared/token-scope', () => {
  it('names each scope\'s prefix', () => {
    expect(TOKEN_PREFIX).toEqual({ admin: 'adm', edit: 'edt', view: 'viw' });
  });

  it('reads a token\'s scope from its prefix and underscore, nothing else', () => {
    expect(scopeOfToken('adm_x')).toBe('admin');
    expect(scopeOfToken('edt_x')).toBe('edit');
    expect(scopeOfToken('viw_x')).toBe('view');
    for (const t of ['admx', 'rec_x', '', null, undefined, 'ADM_x']) expect(scopeOfToken(t)).toBeNull();
  });

  it('ranks view < edit < admin', () => {
    expect(atLeastScope('admin', 'edit')).toBe(true);
    expect(atLeastScope('edit', 'edit')).toBe(true);
    expect(atLeastScope('view', 'edit')).toBe(false);
    expect(atLeastScope(null, 'view')).toBe(false);
  });

  it('a minted token carries its scope\'s prefix', () => {
    for (const p of ['admin', 'edit', 'view'] as Permission[]) expect(scopeOfToken(generateToken(p))).toBe(p);
  });

  it('the paste-back takes an admin key only', () => {
    expect(parseAdminUrl(`https://bharatlas.com/c/Xa9Kp7nQ?key=${TOKEN_PREFIX.admin}_abcdefgh12`)).toMatchObject({ ok: true });
    expect(parseAdminUrl(`https://bharatlas.com/c/Xa9Kp7nQ?key=${TOKEN_PREFIX.edit}_abcdefgh12`)).toMatchObject({ ok: false });
  });
});
