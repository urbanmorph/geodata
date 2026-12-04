// The contact email a contributor leaves is deleted 12 months after they submit:
// the hourly CI housekeeping runs this statement against D1. Run here against the
// real migrations, so a typo or a renamed column fails a test, not the cron.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { migratedDb } from './helpers/sqlite-d1';

const ci = readFileSync(resolve(__dirname, '../../.github/workflows/ci.yml'), 'utf8');
/** The SQL of the ci.yml line holding marker, unquoted from its shell string. */
const sqlOf = (marker: string) => {
  const line = ci.split('\n').find((l) => l.includes(marker));
  return line ? JSON.parse(line.slice(line.indexOf('{'), line.lastIndexOf('}') + 1).replaceAll(`'\\''`, `'`)).sql as string : '';
};
const sql = sqlOf('SET contact_email = NULL');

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

describe('the email on the /docs form is deleted 12 months after sending', () => {
  it('blanks only emails on messages older than 12 months, and keeps the message', () => {
    const forget = sqlOf('UPDATE layer_requests SET email');
    expect(forget).toMatch(/^UPDATE layer_requests SET email = '' WHERE/);
    const db = migratedDb();
    const ins = db.prepare(`INSERT INTO layer_requests (id, created_at, what, email) VALUES (?, ?, 'x', ?)`);
    ins.run('req_old', iso(12, 1), 'old@example.org');
    ins.run('req_new', iso(11, 20), 'new@example.org');
    db.exec(forget);
    expect(db.prepare('SELECT id, email FROM layer_requests ORDER BY id').all())
      .toEqual([{ id: 'req_new', email: 'new@example.org' }, { id: 'req_old', email: '' }]);
  });
});
