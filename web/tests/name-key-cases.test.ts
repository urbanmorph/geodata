// The spelling-tolerant name key is computed in two places: the home search (src/ward-names.ts) and the
// Python build of the derived ward datasets (scripts/build_wards_derived.py). Both read the same cases, so a
// change to one key that the other does not follow fails here or in scripts/test_wards_derived.py.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { nameKey } from '../src/ward-names';

const { cases } = JSON.parse(readFileSync(resolve(__dirname, '../../shared/name_key_cases.json'), 'utf8')) as {
  cases: [string, string][];
};

describe('nameKey shared cases', () => {
  it.each(cases)('%s keys as %s', (text, key) => {
    expect(nameKey(text)).toBe(key);
  });
});
