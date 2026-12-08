"""Names and numbers as the orders print them and as Tesseract reads them: matching keys, Gujarati digits (and
the letters OCR mistakes them for), villages split by ward, and the reservation wording."""
from __future__ import annotations

import difflib
import functools
import re
from typing import NamedTuple

from .translit import translit

GU_DIGITS = str.maketrans('૦૧૨૩૪૫૬૭૮૯', '0123456789')
# Gujarati digits Tesseract reads as look-alike letters; used only where a number is expected
LOOKALIKES = str.maketrans({'ર': '2', 'પ': '5', 'ઈ': '4', 'ડ': '3', 'ઉ': '3', 'O': '0', 'o': '0', 'l': '1',
                            'ા': '', 'ૂ': ''})
WARD = re.compile(r'\s*[(\[]?\s*વ[ોૉ]ર?્?ડ')           # વોર્ડ, વૉર્ડ, and વોડ when OCR drops the r
PART = re.compile(r'\s*[(\[]\s*(ભાગ|પાર્ટ)\s*[)\]]?\s*$')
SHORT_LOOKALIKES = {'દુ': 6, 'દ': 6, 'હ': 9, 'જ': 9, 'વ': 1, 'ઠ': 4, 'ઈ': 4, 'ઝ': 3, 'ઝે': 3, 'ડે': 3, 'ઉ': 3}
ZERO_WIDTH = str.maketrans('', '', '\u200c\u200d\ufeff')
OCR_MARKS = ' |[]«»“”"\'‘’_—–-.,:;॥।'


class Village(NamedTuple):
    base: str        # the village name without its ward note
    part: bool       # the order splits this village between seats
    wards: str       # the wards this seat gets, e.g. '1-4,7-12' ('' when not given)


@functools.lru_cache(maxsize=200_000)
def key(s: str) -> str:
    """A spelling key: aspirates, w/v, z/j and doubled letters folded (Kuchhdi = kuchdi)."""
    s = s.lower()
    for a, b in (('chh', 'c'), ('kh', 'k'), ('gh', 'g'), ('ch', 'c'), ('sh', 's'), ('dh', 'd'), ('th', 't'),
                 ('bh', 'b'), ('jh', 'j'), ('ph', 'f'), ('w', 'v'), ('z', 'j'), ('(ct)', ''), ('(part)', '')):
        s = s.replace(a, b)
    s = re.sub(r'[^a-z]', '', s)
    return re.sub(r'(.)\1+', r'\1', s)


@functools.lru_cache(maxsize=200_000)
def skel(s: str) -> str:
    """Consonants only: survives schwa (Advana / adavana) and vowel-length differences."""
    return re.sub(r'[aeiouy]', '', key(s))


@functools.lru_cache(maxsize=500_000)
def similarity(latin: str, lgd_name: str) -> float:
    """0..1: how alike a transliterated order name and an LGD name are."""
    a, b = key(latin), key(lgd_name)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    sk = difflib.SequenceMatcher(None, skel(latin), skel(lgd_name)).ratio()
    return round(0.6 * difflib.SequenceMatcher(None, a, b).ratio() + 0.4 * sk, 3)


def seat_name_similarity(a: str, b: str) -> float:
    """Two Gujarati seat names: alike in spelling and with the same trailing number (Ranakandorana-1 is not
    Ranakandorana-2, though their letters match)."""
    def number(s: str) -> int | None:
        m = re.search(r'[-\s]([0-9૦-૯રપ]{1,2})\s*$', s)
        return to_int(m.group(1)) if m else None

    def word(s: str) -> str:
        return re.sub(r'[-\s]([0-9૦-૯રપ]{1,2})\s*$', '', s)

    sim = similarity(translit(word(a)), translit(word(b)))
    if number(a) != number(b):
        sim -= 0.3
    return max(sim, 0.0)


def to_int(text: str) -> int | None:
    """The first number in a cell: Gujarati or ASCII digits, with OCR's look-alike letters read as digits."""
    s = (text or '').translate(GU_DIGITS).translate(ZERO_WIDTH)
    for m in re.finditer(r'[0-9રપઈડઉ]+', s):
        if re.search(r'[0-9]', m.group(0)):          # a run with a real digit: its look-alikes are digits too
            d = m.group(0).translate(LOOKALIKES)
            return int(d) if d.isdigit() else None
    letters = re.sub(r'[^઀-૿]', '', s)              # no digit at all: only a lone look-alike counts
    if letters in SHORT_LOOKALIKES:
        return SHORT_LOOKALIKES[letters]
    if 0 < len(letters) <= 2 and all(ch in 'રપઈડઉ' for ch in letters):
        return int(letters.translate(LOOKALIKES))
    return None


def clean(text: str) -> str:
    return ' '.join((text or '').translate(ZERO_WIDTH).split()).strip(OCR_MARKS)


def ward_ranges(tail: str) -> str:
    """'નં ૧ થી ૪, ૭ થી ૧૨' -> '1-4,7-12'."""
    s = tail.translate(GU_DIGITS).replace('થી', '-')
    s = re.sub(r'(?<=[0-9\s,-])[રપ](?=[0-9\s,)-]|$)', lambda m: m.group(0).translate(LOOKALIKES), s)
    return ','.join(re.sub(r'\s+', '', g) for g in re.findall(r'\d+\s*-\s*\d+|\d+', s))


def parse_village(text: str) -> Village:
    t = clean(text)
    m = WARD.search(t)
    if m and m.start() > 0:
        return Village(clean(t[:m.start()]), True, ward_ranges(t[m.end():]))
    p = PART.search(t)
    if p and p.start() > 0:
        return Village(clean(t[:p.start()]), True, '')
    return Village(t, False, '')


def reservation(text: str) -> str:
    """The order's wording for a seat's reservation, in English."""
    t = clean(text).replace(' ', '')
    woman = 'સ્ત્રી' in t or 'સ્રી' in t or 'સ્ત્રિ' in t
    if 'આદિ' in t:
        kind = 'Scheduled Tribe'
    elif 'જાતિ' in t or 'જાત' in t:
        kind = 'Scheduled Caste'
    elif 'પછાત' in t or 'શૈ' in t:
        kind = 'SEBC'
    elif 'બિન' in t or 'અનામત' in t:
        return 'Unreserved'
    elif 'સામા' in t:
        kind = 'General'
    else:
        return ''
    return f'{kind} (woman)' if woman else kind
