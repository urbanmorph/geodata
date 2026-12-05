// Request a layer is reachable from the home page, and /take-part says what happens to a requested layer
// later (owner, 2026-11-29): it stays open and refreshed; extending it is a new request.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const read = (f: string) => readFileSync(resolve(__dirname, '..', f), 'utf8');

describe('Request a layer, promoted', () => {
  it('the home page links to it under the themes, in plain words', () => {
    const home = read('index.template.html');
    const themes = home.slice(home.indexOf('id="themes"'), home.indexOf('</section>', home.indexOf('id="themes"')));
    expect(themes).toContain('<p class="see-all__req">Need a layer that isn’t here? <a href="/take-part#request">Request one</a></p>');
  });
  it('/take-part says a requested layer is kept current and extending it is a new request', () => {
    const page = read('take-part.template.html');
    const section = page.slice(page.indexOf('id="request"'), page.indexOf('id="support"'));
    expect(section).toContain('A requested layer stays open and is refreshed with its sources like every other layer. Extending it later (new cities, new sources) is a new request.');
    expect(section).not.toContain('—');
  });
});
