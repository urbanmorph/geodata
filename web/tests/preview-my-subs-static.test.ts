// @vitest-environment happy-dom
// "Your submissions" on /preview is in the page from the start, drawn as the
// script draws it on a first visit (nothing stored, sync off, passkeys
// available). The script then redraws it at the same size, so the helper text
// and footer under it don't jump down when the script runs (layout shift at
// tablet widths, where they're on screen at load).
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { renderSubmissionSync } from '../src/submission-sync-ui';

const html = readFileSync(resolve(__dirname, '..', 'preview.template.html'), 'utf8');
const panel = () => {
  document.body.innerHTML = html.match(/<aside id="my-subs"[\s\S]*?<\/aside>/)![0];
  return document.getElementById('my-subs')!;
};
const norm = (s: string) => s.replace(/>\s+</g, '><').trim();

describe('preview.template.html: Your submissions at first paint', () => {
  it('is not hidden for script readers (no-JS readers are hidden by CSS)', () => {
    expect(panel().hasAttribute('hidden')).toBe(false);
    expect(html).toMatch(/@media \(scripting: none\) \{\s*#my-subs \{ display: none; \}/);
  });

  it('shows the empty list line the script shows', () => {
    expect(panel().querySelector('#my-subs-list')!.innerHTML).toBe('<p class="my-subs-empty">None on this device yet.</p>');
  });

  it('carries the sync controls exactly as the script draws them when sync is off', () => {
    const box = panel().querySelector<HTMLElement>('#subs-sync')!;
    const prerendered = norm(box.innerHTML);
    const off = { state: () => null, turnOn: async () => {}, turnOff: async () => {}, addPasskey: async () => {}, unlockWithPasskey: async () => {} };
    renderSubmissionSync(box, off, { passkeys: true, onChange: () => {} });
    expect(prerendered).toBe(norm(box.innerHTML));
  });
});
