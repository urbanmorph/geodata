// A real SQLite database built from web/migrations, behind the slice of the D1
// API the handlers use (prepare → bind → run / first / all, and batch), so D1
// queries are tested as SQL against the actual schema rather than a
// hand-written fake that drifts from it. Used by web's tests and collect's
// (collect/tests/functions). node:sqlite is built into Node 22 and enforces
// foreign keys by default, as D1 does.
import { createRequire } from 'node:module';
import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import type { DatabaseSync as DB } from 'node:sqlite';

export type SqliteDb = DB;

// Vite rewrites 'node:sqlite' to a bare 'sqlite' id it can't resolve, so load
// the builtin through Node's own require.
const { DatabaseSync } = createRequire(import.meta.url)('node:sqlite') as { DatabaseSync: typeof DB };

/** In-memory SQLite with every migration applied, in order. */
export function migratedDb(): SqliteDb {
  const db = new DatabaseSync(':memory:');
  const dir = resolve(__dirname, '../../migrations');
  for (const f of readdirSync(dir).filter((x) => x.endsWith('.sql')).sort()) db.exec(readFileSync(resolve(dir, f), 'utf8'));
  return db;
}

// D1 binds undefined as null and booleans as 0/1.
const norm = (v: unknown): unknown => (v === undefined ? null : typeof v === 'boolean' ? Number(v) : v);

/** `raw` as D1, counting the statements it runs (`statements`). */
export function asD1(raw: SqliteDb) {
  const d1 = {
    raw,
    statements: 0,
    prepare(sql: string) {
      let args: never[] = [];
      const q = () => { d1.statements++; return raw.prepare(sql); };
      const stmt = {
        bind(...a: unknown[]) { args = a.map(norm) as never[]; return stmt; },
        // As D1 does, a RETURNING statement's run() carries the returned rows.
        async run() {
          if (/\bRETURNING\b/i.test(sql)) {
            const results = q().all(...args);
            return { success: true, results, meta: { changes: results.length } };
          }
          const r = q().run(...args);
          return { success: true, results: [], meta: { changes: Number(r.changes) } };
        },
        async first<T>() { return (q().get(...args) as T) ?? null; },
        async all<T>() { return { success: true, results: q().all(...args) as T[] }; },
      };
      return stmt;
    },
    // D1 batch(): statements run in order inside one transaction; any failure
    // rolls them all back and rejects.
    async batch(stmts: Array<{ run: () => Promise<unknown> }>) {
      raw.exec('BEGIN');
      try {
        const out = [];
        for (const st of stmts) out.push(await st.run());
        raw.exec('COMMIT');
        return out;
      } catch (e) {
        raw.exec('ROLLBACK');
        throw e;
      }
    },
  };
  return d1;
}

/** A fresh migrated database as a D1Database (`raw` is the SQLite underneath). */
export function sqliteD1(): D1Database & { raw: SqliteDb; statements: number } {
  return asD1(migratedDb()) as unknown as D1Database & { raw: SqliteDb; statements: number };
}
