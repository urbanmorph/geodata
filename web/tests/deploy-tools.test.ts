// The builds hold the Cloudflare key, so what runs beside it is locked: the deploy
// tool comes from tools/deploy's lock file, and no package's install script runs.
import { readFileSync, readdirSync } from 'node:fs';
import { describe, it, expect } from 'vitest';

const read = (p: string) => readFileSync(new URL(`../../${p}`, import.meta.url), 'utf8');
const workflows = readdirSync(new URL('../../.github/workflows', import.meta.url)).filter((f) => f.endsWith('.yml'));
const code = (yml: string) => yml.replace(/^\s*#.*$/gm, '');

describe('deploy tools', () => {
  it.each(workflows)('%s fetches no unlocked tool and runs no install script', (f) => {
    const yml = code(read(`.github/workflows/${f}`));
    expect(yml).not.toMatch(/\bnpx\b/);
    expect(yml).not.toMatch(/npm (i|install)\b/);
    for (const [line] of yml.matchAll(/npm ci.*/g)) expect(line).toContain('--ignore-scripts');
  });

  it('tools/deploy names one exact wrangler, and its lock file holds that one', () => {
    const wanted = JSON.parse(read('tools/deploy/package.json')).dependencies.wrangler;
    expect(wanted).toMatch(/^\d+\.\d+\.\d+$/);
    expect(JSON.parse(read('tools/deploy/package-lock.json')).packages['node_modules/wrangler'].version).toBe(wanted);
  });

  it('the build that reads the live database finds the locked wrangler first', () => {
    const [install, build] = read('.github/workflows/ci.yml').split('- name: build')[0].split('- name: install the deploy tool').slice(-1).concat(read('.github/workflows/ci.yml'));
    expect(install).toContain('node_modules/.bin" >> "$GITHUB_PATH"');
    expect(build.indexOf('GITHUB_PATH')).toBeLessThan(build.indexOf('COMMUNITY_FROM:'));
  });
});
