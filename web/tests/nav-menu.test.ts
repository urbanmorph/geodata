// @vitest-environment happy-dom
// The phone menu (mobile audit polish 2): a real button that says when it is open (aria-expanded), shows ✕
// while open, and closes on Escape with focus back on the button. public/nav-menu.js runs on every page.
import { describe, it, expect, beforeEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
// @ts-expect-error — .mjs import resolves at test time, no type defs
import { renderNav } from '../scripts/shared-chrome.mjs';

const SCRIPT = readFileSync(resolve(__dirname, '../public/nav-menu.js'), 'utf8');

describe('nav-menu.js', () => {
  let btn: HTMLButtonElement;
  beforeEach(() => {
    document.body.innerHTML = renderNav('home').replace(/<script[^>]*><\/script>/g, '');
    new Function(SCRIPT)();
    btn = document.querySelector('.nav-burger')!;
  });

  it('opens and closes the menu, saying so', () => {
    expect(btn.getAttribute('aria-expanded')).toBe('false');
    btn.click();
    expect(btn.getAttribute('aria-expanded')).toBe('true');
    btn.click();
    expect(btn.getAttribute('aria-expanded')).toBe('false');
  });

  it('closes on Escape and puts focus back on the button', () => {
    btn.click();
    const link = document.querySelector<HTMLAnchorElement>('#site-nav a')!;
    link.focus();
    link.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(btn.getAttribute('aria-expanded')).toBe('false');
    expect(document.activeElement).toBe(btn);
  });

  it('leaves Escape alone while the menu is closed', () => {
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(btn.getAttribute('aria-expanded')).toBe('false');
    expect(document.activeElement).not.toBe(btn);
  });
});
