// One atomic rate-limit step on the shared rate_limits table (web submit, the API,
// collect). Each row has an hour window and a day window: independent columns
// on the same row, keyed by a hashed IP (optionally prefixed).

type RunResult = { meta?: { changes?: number } };
type Bound = { run(): Promise<RunResult>; first<T>(): Promise<T | null> };
type DB = { prepare(sql: string): { bind(...values: unknown[]): Pick<Bound, 'run'> } };
type ReturningDB = { prepare(sql: string): { bind(...values: unknown[]): Pick<Bound, 'first'> } };

/** minute is the API's per-minute limit: its keys have their own rows
 *  ("api:" prefix), so it reuses the hour columns. */
export type RateWindow = 'minute' | 'hour' | 'day';

export const WINDOW_MS: Readonly<Record<RateWindow, number>> = { minute: 60_000, hour: 3_600_000, day: 86_400_000 };

const HOUR = { start: 'hour_window_start', count: 'hour_count' } as const;
const COLUMNS = { minute: HOUR, hour: HOUR, day: { start: 'day_window_start', count: 'day_count' } } as const;

/** The upsert: insert the key, or count one more (restarting a window older
 *  than its length at 1). Times are ISO strings, which compare in time order.
 *  ?1 key, ?2 now, ?3 the oldest start still inside the window. `tail` ends it. */
const upsert = (window: RateWindow, tail: string): string => {
  const { start, count } = COLUMNS[window];
  return `INSERT INTO rate_limits (ip_hash, hour_window_start, hour_count, day_window_start, day_count)
       VALUES (?1, ?2, ?4, ?2, ?5)
       ON CONFLICT(ip_hash) DO UPDATE SET
         ${count} = CASE WHEN ${start} <= ?3 THEN 1 ELSE ${count} + 1 END,
         ${start} = CASE WHEN ${start} <= ?3 THEN ?2 ELSE ${start} END
       ${tail}`;
};

const params = (key: string, window: RateWindow, nowMs: number) => [
  key, new Date(nowMs).toISOString(), new Date(nowMs - WINDOW_MS[window]).toISOString(),
  window === 'day' ? 0 : 1, window === 'day' ? 1 : 0,
];

/** Takes one from the key's allowance in this window; false when it is used up.
 *  One atomic upsert (no read-then-write), so two first requests at once both
 *  count and neither fails on the insert, and a parallel burst can't slip past
 *  the limit. A spent key's count stops at the limit. */
export async function bumpWindow(db: DB, key: string, window: RateWindow, limit: number, nowMs = Date.now()): Promise<boolean> {
  const { start, count } = COLUMNS[window];
  const r = await db
    .prepare(upsert(window, `WHERE ${start} <= ?3 OR ${count} < ?6`))
    .bind(...params(key, window, nowMs), limit)
    .run();
  return (r.meta?.changes ?? 0) > 0;
}

/** Like bumpWindow, and when the allowance is used up, the seconds until the
 *  window restarts (the same statement returns the window's start). */
export async function takeWindow(
  db: ReturningDB, key: string, window: RateWindow, limit: number, nowMs = Date.now(),
): Promise<{ ok: true } | { ok: false; retryAfter: number }> {
  const { start, count } = COLUMNS[window];
  const row = await db
    .prepare(upsert(window, `RETURNING ${start}, ${count}`))
    .bind(...params(key, window, nowMs))
    .first<Record<string, string | number>>();
  if (!row || Number(row[count]) <= limit) return { ok: true };
  const windowStart = new Date(String(row[start])).getTime();
  return { ok: false, retryAfter: Math.max(1, Math.ceil((windowStart + WINDOW_MS[window] - nowMs) / 1000)) };
}
