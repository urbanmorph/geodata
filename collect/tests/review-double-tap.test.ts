// A second tap on Approve, Reject or Delete while the first request is still
// on its way must not send it again: each of those buttons runs through busy()
// (src/buttons.ts), which keeps it disabled while it works.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const src = readFileSync(resolve(__dirname, '../src/admin/review.ts'), 'utf8');

describe('review buttons that send', () => {
  it('approve and reject (sheet) are wrapped in busy', () => {
    expect(src).toMatch(/rv-approve[\s\S]{0,200}busy\(/);
    expect(src).toMatch(/rv-reject[\s\S]{0,200}busy\(/);
    expect(src).not.toMatch(/addEventListener\('click', \(\) => void moderate\(/);
  });

  it('delete is wrapped in busy behind its confirm', () => {
    expect(src).toMatch(/confirmTwice\(del, 'Tap to confirm', \(rearm\) => busy\(del,/);
  });

  it('the map tooltip actions are wrapped in busy', () => {
    expect(src).toMatch(/busy\(b, \(\) => moderateFromMap\(/);
  });
});
