import { describe, it, expect } from 'vitest';
import { incrementDownload } from '../functions/lib/counters';
import { sqliteD1 } from './helpers/sqlite-d1';

type CountRow = { layer_id: string; state_code: string; format: string; count: number; last_at: string | null };

// The real schema (web/migrations) behind D1, read back through its SQLite.
function db() {
  const d1 = sqliteD1();
  return Object.assign(d1, {
    rows: () => d1.raw.prepare('SELECT layer_id, state_code, format, count, last_at FROM download_counts').all() as CountRow[],
  });
}

describe('incrementDownload', () => {
  it('inserts a row on first call', async () => {
    const d = db();
    await incrementDownload(d, 'lgd_villages', '', 'parquet');
    expect(d.rows()).toHaveLength(1);
    const only = d.rows()[0];
    expect(only.count).toBe(1);
    expect(only.last_at).toMatch(/^\d{4}-\d{2}-\d{2}T/);
  });

  it('increments the same (layer, state, format) on repeated calls', async () => {
    const d = db();
    await incrementDownload(d, 'lgd_villages', '', 'parquet');
    await incrementDownload(d, 'lgd_villages', '', 'parquet');
    await incrementDownload(d, 'lgd_villages', '', 'parquet');
    expect(d.rows()).toHaveLength(1);
    expect(d.rows()[0].count).toBe(3);
  });

  it('keeps distinct (layer, state, format) tuples in separate rows', async () => {
    const d = db();
    await incrementDownload(d, 'lgd_villages', '', 'parquet');
    await incrementDownload(d, 'lgd_villages', '29', 'parquet');
    await incrementDownload(d, 'lgd_villages', '29', 'kml');
    await incrementDownload(d, 'lgd_districts', '', 'parquet');
    expect(d.rows()).toHaveLength(4);
  });
});
