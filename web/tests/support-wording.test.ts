import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

// Support is an experiment, not a fee (owner, 2026-12-09): the pages say "from Rs 1,000", invite more, and never
// price upkeep ("costs", "keeps one layer current").
const page = (f: string) => readFileSync(resolve(__dirname, '..', f), 'utf8');
const PAGES = ['take-part.template.html', 'about.template.html', 'docs.template.html'];

describe('support reads as an experiment, not a fee', () => {
  it.each(PAGES)('%s never prices upkeep', (f) => {
    const t = page(f);
    expect(t).not.toMatch(/costs? (us )?about Rs/i);
    expect(t).not.toMatch(/keeps one layer current/i);
    expect(t).toMatch(/from Rs 1,000/);
  });
  it('Take part says it is an experiment, that more is welcome and that every layer stays open', () => {
    const t = page('take-part.template.html');
    expect(t).toMatch(/experiment/i);
    expect(t).toMatch(/worth more to you/i);
    expect(t).toMatch(/stays open to everyone/i);
  });
});
