import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

// /privacy names every form that loads Turnstile (mobile audit polish 9): publishing, Report a problem
// (layer-feedback.ts) and the /take-part form.
const privacy = readFileSync(resolve(__dirname, '../privacy.template.html'), 'utf8');

describe('/privacy on Turnstile', () => {
  it('names each form it loads on', () => {
    const line = privacy.match(/<span class="k">Turnstile<\/span>(.*)<\/li>/)?.[1] ?? '';
    for (const form of ['contributing a layer', 'Report a problem', 'Take part', 'on collect']) expect(line).toContain(form);
  });
});
