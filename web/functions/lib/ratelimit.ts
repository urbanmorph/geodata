// Submission rate limit per hashed IP: 5 an hour and 20 a day unless the caller sets its own, on the shared
// rate_limits table. Each window is one atomic upsert (shared/rate-window.ts);
// the old SELECT-then-UPDATE let a parallel burst past the limit.
import { bumpWindow, WINDOW_MS, type RateWindow } from '../../../shared/rate-window';

type RunnableD1 = Pick<D1Database, 'prepare'>;

const LIMITS = { hour: 5, day: 20 };

export async function checkRateLimit(
  db: RunnableD1,
  ipHash: string,
  now: () => Date = () => new Date(),
  limits = LIMITS,
): Promise<{ ok: true } | { ok: false; retryAfter: number }> {
  const t = now().getTime();
  if (!(await bumpWindow(db, ipHash, 'hour', limits.hour, t))) return refused(db, ipHash, 'hour', t);
  if (!(await bumpWindow(db, ipHash, 'day', limits.day, t))) return refused(db, ipHash, 'day', t);
  return { ok: true };
}

/** A refusal with the seconds until the full window ends (read only on refusal). */
async function refused(db: RunnableD1, ipHash: string, window: RateWindow, t: number): Promise<{ ok: false; retryAfter: number }> {
  const col = window === 'hour' ? 'hour_window_start' : 'day_window_start';
  const row = await db.prepare(`SELECT ${col} AS start FROM rate_limits WHERE ip_hash = ?`).bind(ipHash).first<{ start: string }>();
  const start = row ? new Date(row.start).getTime() : t;
  return { ok: false, retryAfter: Math.max(1, Math.ceil((start + WINDOW_MS[window] - t) / 1000)) };
}

/** Gives back the hourly slot checkRateLimit counted, for a send refused
 *  after it (a fixable mistake, or a save that failed on our side), so it
 *  does not use up the hour. The day's count is kept: refused sends still
 *  stop at the daily cap, so a script sending bad files cannot loop for ever.
 *  One atomic statement; the count never goes below zero (a window that
 *  restarted in between is left at its new count, less one at most). Only
 *  call it after checkRateLimit answered ok. */
export async function refundRateLimit(db: RunnableD1, ipHash: string): Promise<void> {
  await db
    .prepare('UPDATE rate_limits SET hour_count = MAX(hour_count - 1, 0) WHERE ip_hash = ?')
    .bind(ipHash)
    .run();
}
