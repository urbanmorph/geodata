// Timing tests on vitest's fake timers (call vi.useFakeTimers() first): Date.now and
// setTimeout move only when told, so a deadline or head start is exact however loaded
// the machine is.
import { vi } from 'vitest';

/** Step the fake clock a millisecond at a time until `work` settles; return its value and
 *  how many milliseconds of fake time it took. Gives up stepping at `limitMs`. */
export async function settle<T>(work: Promise<T>, limitMs = 5000): Promise<{ value: T; ms: number }> {
  let done = false;
  void work.then(() => { done = true; }, () => { done = true; });
  let ms = 0;
  while (!done && ms < limitMs) { await vi.advanceTimersByTimeAsync(1); ms++; }
  return { value: await work, ms };
}
