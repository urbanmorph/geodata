// Indian scripts in Latin letters (shared/indic.mjs).
import { describe, it, expect } from 'vitest';
import { hasIndic, toLatin } from '../../shared/indic.mjs';

const cases: [string, string][] = [
  ['राजस्थान', 'rajasthan'],
  ['वार्ड 26', 'vard 26'],
  ['वार्ड २६', 'vard 26'],
  ['नागपुर रेल्वे स्टेशन', 'nagapur relve steshan'],
  ['भौंरी', 'bhaunri'],
  ['ಕೊಡಗು', 'kodagu'],
  ['ಬೆಂಗಳೂರು', 'bengaluru'],
  ['புதுக்கோட்டை', 'putukkottai'],
  ['తిరుపతి', 'tirupati'],
  ['കണ്ണൂർ', 'kannur'],
  ['ਪੰਜਾਬ', 'panjab'],
  ['সোদপুর', 'sodapur'],
  ['સુરત', 'surat'],
  ['ward 50 हैदराबाद', 'ward 50 haidarabad'],
  ['Pune, Maharashtra', 'Pune, Maharashtra'],
  ['കൊല്ലം', 'kollam'],
  ['విశాఖపట్నం, ఆంధ్ర', 'vishakhapatnam, andhra'],
];

describe('toLatin', () => {
  it.each(cases)('%s reads %s', (text, latin) => {
    expect(toLatin(text)).toBe(latin);
    expect(hasIndic(toLatin(text))).toBe(false);
  });
});
