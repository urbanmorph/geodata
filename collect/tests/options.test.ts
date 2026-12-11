// The category and licence choices in collect come from one table each: the
// form's options, the server's check and the layer picker's group names agree.
import { describe, it, expect } from 'vitest';
import { CATEGORIES, OPEN_LICENCES, CATEGORY_IDS, categoryLabel } from '../src/options';
import { OPEN_LICENCES as ALLOWED } from '../../shared/licences.mjs';
import { THEMES } from '../../shared/themes.mjs';
import { validateSchemaDoc } from '../src/schema/validate-collection';

describe('options', () => {
  it('offers exactly the licences the server accepts, CC0 first (the default, owner 2026-11-20)', () => {
    expect(OPEN_LICENCES.map(([id]) => id).sort()).toEqual(ALLOWED.map((l) => l.id).sort());
    expect(OPEN_LICENCES[0][0]).toBe('CC0-1.0');
  });
  it('the server accepts every category the form offers, and no other', () => {
    expect(CATEGORY_IDS).toEqual(CATEGORIES.map(([id]) => id));
    const doc = (category: string) => ({ version: 1, geometry: ['point'], fields: [], category });
    for (const id of CATEGORY_IDS) expect(validateSchemaDoc(doc(id)).ok).toBe(true);
    expect(validateSchemaDoc(doc('nope')).ok).toBe(false);
  });
  it('offers every bharatlas theme, by its label, with other first (the default)', () => {
    const [other, ...rest] = CATEGORIES;
    expect(other).toEqual(['other', 'Other']);
    expect(Object.fromEntries(CATEGORIES)).toEqual(Object.fromEntries(THEMES));
    expect(rest.map(([id]) => id)).toEqual(THEMES.map(([id]) => id).filter((id) => id !== 'other'));
    expect(CATEGORY_IDS).toContain('economy');
  });
  it('names a catalogue category for the layer picker, falling back to its id', () => {
    expect(categoryLabel('culture')).toBe('Culture & heritage');
    expect(categoryLabel('something-new')).toBe('something-new');
  });
});
