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


LABIAL = {'પ', 'ફ', 'બ', 'ભ', 'મ'}


def translit(s: str, drop_schwa: bool = False) -> str:
    """drop_schwa: also drop a medial inherent a where speech drops it (V C a C V, applied right to left), the
    way LGD often writes names: ઓડદર Oddar, બખરલા Bakharla."""
    out, kind, i = [], [], 0
    s = s.replace(NUKTA, '')

    def put(text: str, k: str) -> None:
        out.append(text)
        kind.append(k)

    while i < len(s):
        ch = s[i]
        nxt = s[i + 1] if i + 1 < len(s) else ''
        if ch in CONS:
            put(CONS[ch], 'C')
            if nxt in SIGN:
                put(SIGN[nxt], 'V')
                i += 1
            elif nxt == VIRAMA:
                i += 1
            elif nxt and (nxt in CONS or nxt in NASAL):
                put('a', 'S')                    # the inherent vowel inside a word
            # a word-final inherent 'a' is dropped (Gujarati schwa deletion): Degam, not Degama
        elif ch in VOW:
            put(VOW[ch], 'V')
        elif ch in NASAL:
            put('m' if nxt in LABIAL else 'n', 'N')
        elif ch in SIGN:
            put(SIGN[ch], 'V')
        elif ch not in SILENT:
            put(ch.translate(DIGITS), 'O')
        i += 1
    if drop_schwa:
        for j in range(len(out) - 1, 1, -1):
            if (kind[j] == 'S' and kind[j - 1] == 'C' and kind[j - 2] in 'VSN' and j + 2 < len(out)
                    and kind[j + 1] == 'C' and kind[j + 2] in 'VS'):
                del out[j], kind[j]
    return ''.join(out).strip().lower()
