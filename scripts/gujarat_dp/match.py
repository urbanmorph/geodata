"""The order's Gujarati names against LGD (English only): talukas to sub-districts, villages to villages.

A village is looked for in its seat's taluka (and the taluka's 'City' sub-district, where LGD files some
villages), then district-wide when nothing there is close; a nes (Maldhari hamlet) district-wide always, since
LGD files some under the next taluka. Methods: exact (same spelling key), alias (a reviewed alias), close
(score >= 0.85), weak (0.70-0.85), other_taluka (alike only to a village filed under another taluka),
duplicate (the best village is already another seat's and the order does
not split it), unmatched (< 0.70: no code given)."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import names
from .translit import translit

CLOSE, WEAK = 0.85, 0.70
QUALIFIED = 0.95              # the score of a qualifier match: the name and its abbreviation both fit, uniquely
ALIASES = Path(__file__).resolve().parent / 'aliases.csv'
PAREN = re.compile(r'\s*\([^)]*\)?')
# a printed qualifier abbreviation: કોટડા (દિ), ઉંડાચ વા. ફ., દેવપુરા ત.: one or two short syllables
ABBR = re.compile(r'^(?P<base>.+?)\s*(?:\(\s*(?P<par>[઀-૿]{1,3})\s*\)|\s(?P<dots>(?:[઀-૿]{1,3}\.\s*){1,3}))$')
# OCR (and the orders' own fonts) confuse these letter pairs: try both spellings
SWAPS = (('ઘ', 'ધ'), ('ધ', 'ઘ'), ('ય', 'ચ'), ('ચ', 'ય'))


def qualifier_of(text: str) -> tuple[str, list[str]] | None:
    """('કોટડા', ['di']) for 'કોટડા (દિ)': the village name and its abbreviated qualifier, one item a word.
    Reads the cell as printed (names.clean would drop the final full stop of 'દેવપુરા ત.')."""
    m = ABBR.match(' '.join(text.translate(names.ZERO_WIDTH).split()).strip(' |[]«»“”"\'‘’_—–-,:;'))
    if not m or not names.clean(m.group('base')):
        return None
    abbr = m.group('par') or m.group('dots')
    return names.clean(m.group('base')), [translit(t) for t in re.split(r'[.\s]+', abbr) if t]


def qualifier_fits(tokens: list[str], words: list[str]) -> bool:
    """Each abbreviated syllable starts its word of the LGD qualifier: di ~ Deodar, va f ~ Vaniya Faliya."""
    if not words or len(tokens) > len(words) or (len(tokens) == 1 and len(words) > 2):
        return False
    for t, w in zip(tokens, words):
        kt, kw = names.key(t), names.key(w)
        st, sw = names.skel(t), names.skel(w)
        if not kt or not kw or kt[0] != kw[0] or not sw.startswith(st):
            return False
    return True


def lgd_qualified(name: str) -> list[tuple[str, list[str]]]:
    """'Kotda Deodar' -> [('Kotda', ['Deodar'])]; 'Vasna (Vatam)' -> [('Vasna', ['Vatam'])]: every split of an
    LGD name into a village name and a qualifier."""
    words = re.sub(r'[()]', ' ', name).split()
    return [(' '.join(words[:k]), words[k:]) for k in range(1, len(words))]


@dataclass
class Match:
    text: str                 # as printed (OCR)
    latin: str                # transliterated, for matching
    part: bool
    wards: str
    lgd_code: str = ''
    lgd_name: str = ''
    subdistrict: str = ''
    score: float = 0.0
    method: str = 'unmatched'
    alternatives: list = field(default_factory=list)    # [(score, lgd row)], best first


def method_for(score: float) -> str:
    return 'close' if score >= CLOSE else 'weak' if score >= WEAK else 'unmatched'


def load_aliases(path: Path = ALIASES, district: str | None = None) -> dict[tuple[str, str], str]:
    """(taluka, order name in Latin, lower case) -> LGD name, from the reviewed alias table."""
    if not path.exists():
        return {}
    with open(path) as f:
        return {(r['taluka'], r['order_latin'].lower()): r['lgd_name'] for r in csv.DictReader(f)
                if district is None or r['district'] == district}


def latin_of(base: str, drop_schwa: bool = False) -> str:
    lat = translit(base, drop_schwa)
    return re.sub(r'\s*nesh?a?$', ' nes', lat)


class Matcher:
    def __init__(self, lgd: list[dict], aliases: dict | None = None):
        self.lgd = lgd
        self.aliases = aliases or {}
        self.by_sd: dict[str, list[dict]] = {}
        for v in lgd:
            self.by_sd.setdefault(v['subdistrict'], []).append(v)
        self.nes = [v for v in lgd if v['name'].lower().endswith(' nes')]

    def taluka(self, label: str) -> tuple[str, float]:
        """The LGD sub-district a Gujarati taluka name stands for, and how alike they are."""
        lat = translit(names.clean(label))
        best = max(((names.similarity(lat, sd.replace(' City', '')), sd) for sd in self.by_sd
                    if not sd.endswith(' City')), default=(0.0, ''))
        return best[1], best[0]

    def pool(self, taluka: str) -> list[dict]:
        k = names.skel(taluka)[:4]
        cities = [v for sd, vs in self.by_sd.items() if sd.endswith(' City') and names.skel(sd)[:4] == k for v in vs]
        return self.by_sd.get(taluka, []) + cities

    def _alias(self, taluka: str, latin: str) -> str | None:
        """The reviewed LGD name for an order name this taluka's alias table spells alike (OCR varies)."""
        best = max(((names.similarity(latin, k), v) for (t, k), v in self.aliases.items() if t == taluka),
                   default=(0.0, None))
        return best[1] if best[0] >= CLOSE else None

    def _ranked(self, latins: list[str], pool: list[dict]) -> list[tuple[float, dict]]:
        scored = [(max(names.similarity(lat, v['name']) for lat in latins), v) for v in pool]
        return sorted(scored, key=lambda s: -s[0])[:5]

    def _qualified(self, text: str, taluka: str) -> dict | None:
        """The one village of the taluka whose LGD name is the printed name plus a qualifier the printed
        abbreviation stands for (કોટડા (દિ) = Kotda Deodar); None when no village or several fit."""
        q = qualifier_of(text)
        if not q or not taluka:
            return None
        lats = {latin_of(q[0]), latin_of(q[0], True)}
        fits = [v for v in self.pool(taluka)
                if any(max(names.similarity(lat, b) for lat in lats) >= CLOSE and qualifier_fits(q[1], words)
                       for b, words in lgd_qualified(v['name']))]
        return fits[0] if len(fits) == 1 else None

    def match(self, text: str, taluka: str) -> Match:
        v = names.parse_village(text)
        bare = PAREN.sub('', v.base).strip() or v.base
        spellings = [bare, v.base] + [bare.replace(a, b) for a, b in SWAPS if a in bare]
        latins = list(dict.fromkeys([latin_of(x) for x in spellings] + [latin_of(x, True) for x in spellings]))
        m = Match(text, latins[0], v.part, v.wards)
        alias = self._alias(taluka, latins[0])
        if alias:
            hit = next((x for x in self.pool(taluka) + self.lgd if x['name'] == alias), None)
            if hit:
                return self._take(m, 1.0, hit, 'alias', [(1.0, hit)])
        hit = self._qualified(text, taluka)
        if hit:
            return self._take(m, QUALIFIED, hit, 'qualifier', [(QUALIFIED, hit)])
        is_nes = latins[0].endswith(' nes')
        ranked = self._ranked(latins, self.pool(taluka) + (self.nes if is_nes else []))
        if not ranked or ranked[0][0] < CLOSE:
            wide = self._ranked(latins, self.lgd)
            if wide and (not ranked or wide[0][0] >= ranked[0][0] + 0.03):
                ranked = wide
        if not ranked:
            return m
        score, hit = ranked[0]
        meth = 'exact' if names.key(latins[0]) == names.key(hit['name']) else method_for(score)
        if taluka and meth != 'unmatched' and hit not in self.pool(taluka) and not (is_nes and hit in self.nes):
            meth = 'other_taluka'          # only a village of another taluka is alike: likely not this one
        return self._take(m, score, hit, meth, ranked)

    @staticmethod
    def _take(m: Match, score: float, hit: dict, method: str, ranked: list) -> Match:
        m.alternatives = ranked
        m.score = round(score, 3)
        m.method = method
        if method != 'unmatched':
            m.lgd_code, m.lgd_name, m.subdistrict = hit['code'], hit['name'], hit['subdistrict']
        return m


def assign(matcher: Matcher, rows: list[tuple[str, str]]) -> list[Match]:
    """Match every (taluka, printed village) and give each LGD village to one entry, best scores first: an
    entry whose best village is taken moves to its next good one. Villages the order splits (wards, part) may
    share a code; an unsplit name whose only good village is taken keeps it, marked duplicate."""
    got = [matcher.match(text, taluka) for taluka, text in rows]
    owner: dict[str, int] = {}
    for i in sorted(range(len(got)), key=lambda i: -got[i].score):
        g = got[i]
        if not g.lgd_code or g.method == 'alias':
            if g.lgd_code:
                owner.setdefault(g.lgd_code, i)
            continue
        if g.part or g.lgd_code not in owner:
            owner.setdefault(g.lgd_code, i)
            continue
        if got[owner[g.lgd_code]].part:
            continue
        for score, hit in g.alternatives[1:]:
            if score >= max(WEAK, g.score - 0.15) and hit['code'] not in owner:
                g.lgd_code, g.lgd_name, g.subdistrict = hit['code'], hit['name'], hit['subdistrict']
                g.score, g.method = round(score, 3), method_for(score)
                owner[hit['code']] = i
                break
        else:
            g.method = 'duplicate'
    return got
