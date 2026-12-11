import { describe, it, expect } from 'vitest';
import { communityFetchFailed, COMMUNITY_FETCH_TIMEOUT_MS } from '../scripts/community-fetch.mjs';

// A failed read of the accepted submissions used to warn and build an empty community grid, which
// on main deployed bharatlas.com with every community card missing (audit 12 Dec 2026).
describe('communityFetchFailed', () => {
  it('stops the build when it reads the live database (main, CI)', () => {
    expect(() => communityFetchFailed('remote', new Error('auth'), () => {})).toThrow(/community fetch \(remote\) failed: auth/);
  });
  it('a local build carries on with an empty grid, and says so', () => {
    const said: string[] = [];
    expect(communityFetchFailed('local', new Error('no local db'), (m: string) => said.push(m))).toEqual([]);
    expect(said[0]).toMatch(/empty community grid/);
  });
  it('the database call has a time limit, so a hung wrangler cannot hang the deploy', () => {
    expect(COMMUNITY_FETCH_TIMEOUT_MS).toBeGreaterThan(0);
    expect(COMMUNITY_FETCH_TIMEOUT_MS).toBeLessThanOrEqual(180_000);
  });
});
