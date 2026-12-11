// CI's "vitest" step (npm test) runs the suite once. A pull request's build step
// then only prerenders and bundles (build:ci), so the suite does not run twice;
// a build that deploys (push to main, manual, hourly) keeps `npm run build`,
// which runs the suite again over the pages it prerendered from the live D1.
import { readFileSync } from 'node:fs';
import { describe, it, expect } from 'vitest';

const read = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8');
const scripts = JSON.parse(read('../package.json')).scripts as Record<string, string>;
const buildStep = read('../../.github/workflows/ci.yml').split('- name: build')[1].split('- name:')[0];

describe('CI build step', () => {
  it('build:ci prerenders and bundles without vitest; build still runs it', () => {
    expect(scripts['build:ci']).toBe('node scripts/prerender.mjs && vite build');
    expect(scripts.build).toBe('node scripts/prerender.mjs && vitest run && vite build');
  });

  it('a deploy build runs npm run build, any other build:ci', () => {
    const deploy = "((github.event_name == 'push' && github.ref == 'refs/heads/main') || github.event_name == 'workflow_dispatch' || github.event_name == 'schedule')";
    expect(buildStep).toContain(`run: npm run \${{ ${deploy} && 'build' || 'build:ci' }}`);
  });
});
