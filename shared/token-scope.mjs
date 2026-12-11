// A share token's prefix is its scope ("adm_…" admin, "edt_…" edit, "viw_…"
// view). One table for web's token minting (web/functions/lib/tokens.ts), the
// /preview paste-back and collect. The npm MCP ships mcp/ alone and keeps its
// own copy (mcp/collect-links.js), pinned to this one by its tests.

export const TOKEN_PREFIX = Object.freeze({ admin: 'adm', edit: 'edt', view: 'viw' });

const SCOPE_RANK = Object.freeze({ view: 0, edit: 1, admin: 2 });
const SCOPES = Object.entries(TOKEN_PREFIX);

/** The scope a token grants ('admin' | 'edit' | 'view'), or null when it has none. */
export function scopeOfToken(token) {
  const t = typeof token === 'string' ? token : '';
  return SCOPES.find(([, prefix]) => t.startsWith(`${prefix}_`))?.[0] ?? null;
}

/** Whether a `have` scope can do what `need` asks (view < edit < admin). */
export const atLeastScope = (have, need) => (SCOPE_RANK[have] ?? -1) >= SCOPE_RANK[need];
