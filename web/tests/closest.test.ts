// The closest real name to a misspelt one (closest.ts).
import { describe, it, expect } from 'vitest';
import { closest, closestBySound, distance, namesOf } from '../src/closest';

const names = namesOf(['Lucknow', 'Tikamgarh', 'Hyderabad', 'Pudukkottai', 'Goa', 'Puri', 'Pune', 'Karnataka']);

describe('distance', () => {
  it('counts letters wrong, missing, extra or swapped, and stops past the most allowed', () => {
    expect(distance('goa', 'goa', 2)).toBe(0);
    expect(distance('licknow', 'lucknow', 2)).toBe(1);
    expect(distance('lcuknow', 'lucknow', 2)).toBe(1);
    expect(distance('abcdef', 'uvwxyz', 2)).toBe(3);
    expect(distance('ab', 'abcdef', 2)).toBe(3);
  });
});
describe('closest', () => {
  it('puts a slip right', () => {
    expect(closest('licknow', names)).toBe('Lucknow');
    expect(closest('tikamgharh', names)).toBe('Tikamgarh');
    expect(closest('karnatka', names)).toBe('Karnataka');
  });
  it('leaves alone a real name, a short word, another first letter and a word far from all', () => {
    for (const w of ['lucknow', 'Lukknow'.replace('kk', 'ck'), 'pune', 'puna', 'mucknow', 'timbuktu', '']) expect(closest(w, names), w).toBeNull();
  });
});
describe('closestBySound', () => {
  const all: [typeof names, number] = [names, 7];
  it('finds the English spelling of a name read out of an Indian script', () => {
    expect(closestBySound('haidarabad', all)).toBe('Hyderabad');
    expect(closestBySound('putukkottai', all)).toBe('Pudukkottai');
    expect(closestBySound('lakhanau', all)).toBe('Lucknow');
    expect(closestBySound('gova', all)).toBe('Goa');
    expect(closestBySound('patana', [namesOf(['Patan', 'Patna']), 7])).toBe('Patna');
    expect(closestBySound('lakhanau', all, [namesOf(['Lakhani']), 7]), 'the first list wins').toBe('Lucknow');
    expect(closestBySound('vard', [namesOf(['ward']), 1], [namesOf(['Wardha']), 7])).toBe('ward');
  });
  it('gives nothing for a word that only shares a few consonants', () => {
    expect(closestBySound('chhip', [namesOf(['Chabua']), 7])).toBeNull();
    expect(closestBySound('a', all)).toBeNull();
  });
});
