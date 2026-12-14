// The hourly CI gate rebuilds the site when a submission was accepted after the
// last deploy's mark (deploy_marks, migration 0027). It looked at accepted_at in
// the last 70 minutes, so an accept was lost for good when one run failed, ran
// late or its deploy failed. The statements are read from ci.yml and run here
// against the real migrations, so a typo fails a test, not the cron.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { migratedDb } from './helpers/sqlite-d1';

const ci = readFileSync(resolve(__dirname, '../../.github/workflows/ci.yml'), 'utf8');
const shellVar = (name: string) => {
  const m = new RegExp(`${name}="([^"]+)"`).exec(ci);
  if (!m) throw new Error(`${name} not found in ci.yml`);
  return m[1];
};
const GATE = shellVar('GATE_SQL');
const NOW = shellVar('NOW_SQL');
const MARK = shellVar('MARK_SQL');

function db() {
  const d = migratedDb();
  const ins = d.prepare(`INSERT INTO submissions (id, created_at, status, name, category, license, attribution, source_url, format, bytes, ip_hash, r2_key, accepted_at)
    VALUES (?, '2026-12-01T00:00:00.000Z', ?, 'x', 'environment', 'CC0-1.0', 'x', 'https://x', 'geojson', 1, 'h', 'k', ?)`);
  return {
    d,
    add: (id: string, status: string, acceptedAt: string | null) => ins.run(id, status, acceptedAt),
    mark: (at: string) => d.prepare(MARK).run(at),
    rebuild: () => (d.prepare(GATE).get() as { rebuild: number }).rebuild,
    markAt: () => (d.prepare("SELECT at FROM deploy_marks WHERE name = 'web'").get() as { at: string } | undefined)?.at,
  };
}

describe('hourly rebuild gate', () => {
  it('rebuilds when there is no mark yet (first run after the migration)', () => {
    expect(db().rebuild()).toBe(1);
  });

  it('rebuilds for an accept after the mark, however many hours later the run is', () => {
    const t = db();
    t.mark('2026-12-10 10:00:00');
    t.add('a', 'accepted', '2026-12-10 10:00:01');
    expect(t.rebuild()).toBe(1);
  });

  it('does not rebuild for accepts at or before the mark (they were in that build)', () => {
    const t = db();
    t.add('a', 'accepted', '2026-12-10 09:59:59');
    t.add('b', 'accepted', '2026-12-10 10:00:00');
    t.add('c', 'accepted', null); // accepted before accepted_at existed
    t.mark('2026-12-10 10:00:00');
    expect(t.rebuild()).toBe(0);
  });

  it('does not rebuild for pending or rejected submissions', () => {
    const t = db();
    t.mark('2026-12-10 10:00:00');
    t.add('p', 'pending', null);
    t.add('r', 'rejected', '2026-12-10 11:00:00');
    expect(t.rebuild()).toBe(0);
  });

  it('the mark is D1 time in the same format as accepted_at', () => {
    const now = (migratedDb().prepare(NOW).get() as { now: string }).now;
    expect(now).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);
  });

  it('the mark write is an upsert that always takes the time of the deploy just made', () => {
    const t = db();
    t.mark('2026-12-10 10:00:00');
    expect(t.markAt()).toBe('2026-12-10 10:00:00');
    t.mark('2026-12-10 11:00:00');
    expect(t.markAt()).toBe('2026-12-10 11:00:00');
    // An older build deployed last (never expected with one run at a time) moves the mark back:
    // that only rebuilds again, where keeping the later mark could skip an accept.
    t.mark('2026-12-10 10:30:00');
    expect(t.markAt()).toBe('2026-12-10 10:30:00');
    expect(t.d.prepare('SELECT COUNT(*) n FROM deploy_marks').get()).toEqual({ n: 1 });
  });
});

describe('ci.yml deploy mark steps', () => {
  const step = (name: string) => ci.split(`- name: ${name}`)[1]?.split('- name:')[0] ?? '';
  const deployIf = "if: github.event_name == 'push' && github.ref == 'refs/heads/main' || github.event_name == 'workflow_dispatch' || github.event_name == 'schedule'";

  it('notes the time before the build reads D1 and writes the mark only after the deploy', () => {
    const order = ['- name: note the deploy mark time', '- name: build', '- name: deploy to cloudflare pages', '- name: record the deploy mark'].map((s) => ci.indexOf(s));
    expect(order.every((i) => i > 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
  });

  it('runs both on every trigger that deploys, and a failed mark write only warns', () => {
    for (const name of ['note the deploy mark time', 'record the deploy mark']) expect(step(name)).toContain(deployIf);
    const record = step('record the deploy mark');
    expect(record).toContain('::warning::');
    expect(record).not.toMatch(/exit 1/);
    expect(record).toMatch(/params/); // the time goes in as a bound parameter, never spliced into SQL
  });

  it('the gate no longer looks at a fixed window', () => {
    expect(ci).not.toMatch(/-70 minutes/);
  });
});
