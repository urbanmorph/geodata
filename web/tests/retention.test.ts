// One rule (owner, 2026-12-17): personal data is kept one year, then deleted by the hourly CI
// housekeeping. What a person publishes (a layer, a collect point, a credit) stays with it. Each
// statement in ci.yml is run here against the real migrations, so a renamed column fails a test.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { migratedDb, type SqliteDb } from './helpers/sqlite-d1';

const ci = readFileSync(resolve(__dirname, '../../.github/workflows/ci.yml'), 'utf8');
const sqlOf = (marker: string) => {
  const line = ci.split('\n').find((l) => l.includes(marker));
  if (!line) throw new Error(`no ci.yml statement for ${marker}`);
  return JSON.parse(line.slice(line.indexOf('{'), line.lastIndexOf('}') + 1).replaceAll(`'\\''`, `'`)).sql as string;
};

const ago = (days: number) => new Date(Date.now() - days * 86400e3).toISOString();
const OLD = ago(370);
const NEW = ago(300);

/** Insert a row, filling every NOT NULL column without a default with a placeholder. */
function put(db: SqliteDb, table: string, row: Record<string, unknown>) {
  const cols = db.prepare(`SELECT name, type, "notnull" AS nn, dflt_value AS d FROM pragma_table_info(?)`).all(table) as
    { name: string; type: string; nn: number; d: unknown }[];
  const full: Record<string, unknown> = {};
  for (const c of cols) if (c.nn && c.d === null) full[c.name] = /INT|REAL/i.test(c.type) ? 1 : 'x';
  Object.assign(full, row);
  const keys = Object.keys(full);
  db.prepare(`INSERT INTO ${table} (${keys.join(',')}) VALUES (${keys.map(() => '?').join(',')})`).run(...keys.map((k) => full[k]));
}
const all = (db: SqliteDb, sql: string) => db.prepare(sql).all();
/** A fresh migrated database; rows here stand alone, so their parent rows are not needed. */
const fresh = () => { const db = migratedDb(); db.exec('PRAGMA foreign_keys = OFF'); return db; };

describe('personal data is deleted one year after it was given', () => {
  it('clears the IP hash on contributions, requests, collect maps, points and photos, keeping the rows', () => {
    for (const [table, extra] of [['submissions', { status: 'accepted' }], ['layer_requests', {}], ['collections', {}],
      ['records', { status: 'published' }], ['collect_photos', {}]] as const) {
      const db = fresh();
      put(db, table, { id: 'old', created_at: OLD, ip_hash: 'h1', ...extra });
      put(db, table, { id: 'new', created_at: NEW, ip_hash: 'h2', ...extra });
      db.exec(sqlOf(`UPDATE ${table} SET ip_hash`));
      expect(all(db, `SELECT id, ip_hash FROM ${table} ORDER BY id`), table)
        .toEqual([{ id: 'new', ip_hash: 'h2' }, { id: 'old', ip_hash: '' }]);
    }
  });

  it('clears the name on a collect point its map rejected; a published point keeps its credit', () => {
    const db = fresh();
    put(db, 'records', { id: 'rej', created_at: OLD, ip_hash: 'h', status: 'rejected', contributor: 'Asha' });
    put(db, 'records', { id: 'pub', created_at: OLD, ip_hash: 'h', status: 'published', contributor: 'Ravi' });
    put(db, 'records', { id: 'new', created_at: NEW, ip_hash: 'h', status: 'rejected', contributor: 'Mina' });
    db.exec(sqlOf('UPDATE records SET ip_hash'));
    expect(all(db, 'SELECT id, contributor FROM records ORDER BY id'))
      .toEqual([{ id: 'new', contributor: 'Mina' }, { id: 'pub', contributor: 'Ravi' }, { id: 'rej', contributor: null }]);
  });

  it('deletes publish attempt logs older than a year, on the site and on collect', () => {
    for (const table of ['submit_attempts', 'collect_attempts']) {
      const db = fresh();
      put(db, table, { created_at: '2024-01-01 00:00:00' });
      put(db, table, { created_at: NEW });
      db.exec(sqlOf(`DELETE FROM ${table}`));
      expect(all(db, `SELECT created_at FROM ${table}`), table).toEqual([{ created_at: NEW }]);
    }
  });

  it('deletes a year-old entry to the challenge whole: what we published is in web/challenge.json', () => {
    const db = fresh();
    put(db, 'challenge_entries', { id: 'old', created_at: OLD, client_key: 'a' });
    put(db, 'challenge_entries', { id: 'new', created_at: NEW, client_key: 'b' });
    db.exec(sqlOf('DELETE FROM challenge_entries'));
    expect(all(db, 'SELECT id FROM challenge_entries')).toEqual([{ id: 'new' }]);
  });

  it('replaces the IP hash on a year-old vote with one linked to no one, so the count stays', () => {
    for (const [table, key] of [['layer_votes', 'layer_id'], ['submission_ratings', 'submission_id']]) {
      const db = fresh();
      put(db, table, { [key]: 'a', ip_hash: 'h1', created_at: OLD });
      put(db, table, { [key]: 'a', ip_hash: 'h2', created_at: OLD });
      put(db, table, { [key]: 'a', ip_hash: 'h3', created_at: NEW });
      const sql = sqlOf(`UPDATE ${table} SET ip_hash`);
      db.exec(sql);
      db.exec(sql);                                        // hourly: a second run changes nothing
      const rows = all(db, `SELECT ip_hash FROM ${table} ORDER BY created_at, ip_hash`) as { ip_hash: string }[];
      expect(rows, table).toHaveLength(3);
      expect(rows.filter((r) => r.ip_hash.startsWith('gone:')), table).toHaveLength(2);
      expect(rows.map((r) => r.ip_hash), table).toContain('h3');
    }
  });

  it('runs every statement on the same one-year cut-off', () => {
    const lines = ci.split('\n').filter((l) => /run "(.+) (older than|after) (12 months|a year)/.test(l));
    expect(lines.length).toBeGreaterThanOrEqual(11);
    for (const l of lines) expect(l).toContain(`'\\''-12 months'\\''`);
  });
});
