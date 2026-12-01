// The contact email a contributor leaves is deleted 12 months after they submit:
// the hourly CI housekeeping runs this statement against D1. Run here against the
// real migrations, so a typo or a renamed column fails a test, not the cron.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { migratedDb } from './helpers/sqlite-d1';

const ci = readFileSync(resolve(__dirname, '../../.github/workflows/ci.yml'), 'utf8');
const line = ci.split('\n').find((l) => l.includes('SET contact_email = NULL'));
const sql = line ? JSON.parse(line.slice(line.indexOf('{'), line.lastIndexOf('}') + 1).replaceAll(`'\\''`, `'`)).sql : '';

const iso = (monthsAgo: number, days = 0) => {
  const d = new Date();
  d.setUTCMonth(d.getUTCMonth() - monthsAgo);
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString();
};

describe('contact emails are deleted 12 months after submitting', () => {
  it('clears only addresses on submissions older than 12 months, and keeps the submission', () => {
    expect(sql).toMatch(/UPDATE submissions SET contact_email = NULL/);
    const db = migratedDb();
    const ins = db.prepare(`INSERT INTO submissions (id, created_at, status, name, category, license, attribution, source_url, format, bytes, ip_hash, r2_key, contact_email)
      VALUES (?, ?, 'accepted', 'x', 'environment', 'CC0-1.0', 'x', 'https://x', 'geojson', 1, 'h', 'k', ?)`);
    ins.run('old', iso(12, 1), 'old@example.org');
    ins.run('new', iso(11, 20), 'new@example.org');
    db.exec(sql);
    const rows = db.prepare('SELECT id, contact_email FROM submissions ORDER BY id').all();
    expect(rows).toEqual([{ id: 'new', contact_email: 'new@example.org' }, { id: 'old', contact_email: null }]);
  });
});
