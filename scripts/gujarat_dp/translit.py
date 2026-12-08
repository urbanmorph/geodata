"""Gujarati script to a plain lower-case Latin spelling, close to how LGD writes Gujarat village names (Advana,
Bakharla). Only for matching: names.key() then folds aspirates, doubled letters and vowels."""
from __future__ import annotations

CONS = {'ક': 'k', 'ખ': 'kh', 'ગ': 'g', 'ઘ': 'gh', 'ઙ': 'n', 'ચ': 'ch', 'છ': 'chh', 'જ': 'j', 'ઝ': 'jh', 'ઞ': 'n',
        'ટ': 't', 'ઠ': 'th', 'ડ': 'd', 'ઢ': 'dh', 'ણ': 'n', 'ત': 't', 'થ': 'th', 'દ': 'd', 'ધ': 'dh', 'ન': 'n',
        'પ': 'p', 'ફ': 'f', 'બ': 'b', 'ભ': 'bh', 'મ': 'm', 'ય': 'y', 'ર': 'r', 'લ': 'l', 'ળ': 'l', 'વ': 'v',
        'શ': 'sh', 'ષ': 'sh', 'સ': 's', 'હ': 'h'}
VOW = {'અ': 'a', 'આ': 'a', 'ઇ': 'i', 'ઈ': 'i', 'ઉ': 'u', 'ઊ': 'u', 'ઋ': 'ru', 'એ': 'e', 'ઐ': 'ai', 'ઓ': 'o',
       'ઔ': 'au', 'ઍ': 'e', 'ઑ': 'o'}
SIGN = {'ા': 'a', 'િ': 'i', 'ી': 'i', 'ુ': 'u', 'ૂ': 'u', 'ૃ': 'ru', 'ે': 'e', 'ૈ': 'ai', 'ો': 'o', 'ૌ': 'au',
        'ૅ': 'e', 'ૉ': 'o'}
VIRAMA, NUKTA = '્', '઼'
NASAL = {'ં', 'ઁ'}
SILENT = {'ઃ', '‌', '‍'}
DIGITS = str.maketrans('૦૧૨૩૪૫૬૭૮૯', '0123456789')


def translit(s: str) -> str:
    out, i = [], 0
    s = s.replace(NUKTA, '')
    while i < len(s):
        ch = s[i]
        if ch in CONS:
            out.append(CONS[ch])
            nxt = s[i + 1] if i + 1 < len(s) else ''
            if nxt in SIGN:
                out.append(SIGN[nxt])
                i += 1
            elif nxt == VIRAMA:
                i += 1
            elif nxt and (nxt in CONS or nxt in NASAL):
                out.append('a')                  # the inherent vowel inside a word
            # a word-final inherent 'a' is dropped (Gujarati schwa deletion): Degam, not Degama
        elif ch in VOW:
            out.append(VOW[ch])
        elif ch in NASAL:
            out.append('n')
        elif ch in SIGN:
            out.append(SIGN[ch])
        elif ch not in SILENT:
            out.append(ch.translate(DIGITS))
        i += 1
    return ''.join(out).strip().lower()
