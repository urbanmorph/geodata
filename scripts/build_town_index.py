"""
Build the towns and wards the search reads, from the ward maps that hold many towns (MULTI_TOWN: the all-India
ward map sbm_wards, West Bengal's wb_amrut_wards and livingatlas_wards, the towns no other map has):

  shared/town_index.json  every town once, with its state, ward count and extent. The layer search finds a ward
                          map by any of its towns (site, API and MCP); the home search answers "Panaji, Goa:
                          31 wards" with a link that opens the map on the town.
  shared/town_wards.json  each town's wards: number, name and extent. The home search answers a ward by its name
                          ("Chamunda Vihar is ward 12 in Kashipur") or its number ("ward 12 panaji").
  shared/town_localities.json  each town's localities (a colony, a para, a neighbourhood): names only, for the
                          search, never a map. "Maharani Veedhi is in Visakhapatnam" opens the ward map there, framed
                          on it. The names come from Swachh Bharat Mission's localities, West Bengal AMRUT's and
                          OpenStreetMap's neighbourhoods (via a pinned Overture release, ODbL, credited in each
                          answer); each is placed in the ward its point lies in, on every ward
                          map: a map of many towns gives its town, a city ward map (wards_<city>) the
                          ward number that map shows. A ward map added or re-baked means running this
                          again (web/tests/ward-search-coverage.test.ts says so), and its towns and
                          localities follow.

The layers themselves are not changed (their rows stay as published). The index is a reading of them:
  - a town is its ULB code; rows without one group by name and state;
  - its name is the one most of its wards carry, cleaned of the kind of body ("(M Cl)", "Nagar Panchayat",
    "Municipal Council") and of stray markup; other spellings that many of its wards share are kept for search;
  - its state is the one most of its wards carry, spelt right ("Andhra Pradhesh", "Telanagana");
  - its extent leaves out wards whose centre lies far from the town's (a ward filed under the wrong town);
  - two codes with one name in one place (Pernem, "Pernem Municipal Council") are one town; a town in two of
    the layers is the one with more wards;
  - a ward's name is left out when it only says its number ("Ward 12") or its town's name.

Reads only the name, code, state, ward and extent columns of each published parquet (and, for the localities,
the ward shapes and the locality names and points), cached in data/town-index/ (every source is published, so the
cache can always be rebuilt from it); a second run with the same sources changes nothing.
web/tests/ward-search-coverage.test.ts fails when a layer here changes and this has not been run again.

Usage:
    python3 scripts/build_town_index.py            # build (downloads the columns once)
    python3 scripts/build_town_index.py --refresh  # read the parquets again
"""
from __future__ import annotations

import difflib
import html
import json
import math
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_wards_derived import name_key  # noqa: E402
from pipeline import download, log, write_atomic  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / 'catalog.json'
OUT = ROOT / 'shared' / 'town_index.json'
WARDS_OUT = ROOT / 'shared' / 'town_wards.json'
LOCALITIES_OUT = ROOT / 'shared' / 'town_localities.json'
CACHE_DIR = ROOT / 'data' / 'town-index'
# The ward maps that hold many towns, and how to read a town, its state and each ward from them.
MULTI_TOWN = ('sbm_wards', 'wb_amrut_wards', 'livingatlas_wards')
LAYER = 'sbm_wards'
TOWN_ID_TAG = {'sbm_wards': 's', 'wb_amrut_wards': 'w', 'livingatlas_wards': 'l'}  # a town id's first letter
STRAY_KM = 25          # a ward whose centre is further than this from the town's middle is left out of its extent
SAME_TOWN_KM = 15      # two codes with one name closer than this are one town
AKA_SHARE = 0.25       # another spelling is kept for search when at least this share of a town's wards carry it
SPELLING = 0.6         # ... and it is a spelling of the name, not another town's (Varkala's wards filed as Thiruvananthapuram)

STATES = [
    'Andaman and Nicobar Islands', 'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chandigarh',
    'Chhattisgarh', 'Dadra and Nagar Haveli and Daman and Diu', 'Delhi', 'Goa', 'Gujarat', 'Haryana',
    'Himachal Pradesh', 'Jammu and Kashmir', 'Jharkhand', 'Karnataka', 'Kerala', 'Ladakh', 'Lakshadweep',
    'Madhya Pradesh', 'Maharashtra', 'Manipur', 'Meghalaya', 'Mizoram', 'Nagaland', 'Odisha', 'Puducherry',
    'Punjab', 'Rajasthan', 'Sikkim', 'Tamil Nadu', 'Telangana', 'Tripura', 'Uttar Pradesh', 'Uttarakhand',
    'West Bengal',
]
_STATE_KEYS = {re.sub(r'[^a-z]', '', s.lower()): s for s in STATES}
# Union territories as the sources spell them, shorter than their names ("Daman & Diu", "Andaman & Nicobar")
_DNHDD = 'Dadra and Nagar Haveli and Daman and Diu'
_STATE_KEYS.update({'andamanandnicobar': 'Andaman and Nicobar Islands', 'damananddiu': _DNHDD,
                    'dadranagarhaveli': _DNHDD, 'dadraandnagarhaveli': _DNHDD})

# The kind of body, said in words, at either end of a name, misspelt as the sources misspell it ("Municipal
# Concil", "Corportion", "Municiple"). Spaces optional: sources glue them ("Municipalcouncilramtek").
_MUNI = r'mun\w{0,3}ci?a?p\w{0,2}le?'
_BODY = r'(?:council|concil|coucil|corporation|corportion|corp\.?|committee|board)'
_KINDS = [
    rf'(?:city\s*)?{_MUNI}\s*{_BODY}', rf'{_MUNI}ity', r'nagar\s*palika\s*parishad', r'nagar\s*palika',
    r'nagar\s*parishad', r'nag[ae]r\s*panchayat', r'nagar\s*nigam', r'town\s*panchayat',
    r'notified\s*area\s*(?:council|committee)', r'mahanagara\s*palike', r'city\s*corporation', r'corporation',
]
_KIND_RE = '|'.join(_KINDS)
_LEAD = re.compile(rf'^(?:(?:{_KIND_RE})(?:\s+of\b)?|(?:np|npp|mc|cmc|tmc)\b)\s*', re.I)
_TRAIL = re.compile(rf'\s*(?:{_KIND_RE})$', re.I)
# Short forms at the end: "Halol (M)", "Batala(Mcl)", "Jhalawar(M.Council", "Mundervan NP", "Mandvi_S".
_TRAIL_SHORT = re.compile(r'\s*(?:\([^)]*\)*|\b(?:np|npp|npc|nac|mc|mcl|m cl|cmc|tmc|m\.?\s*corp)\b\.?|_[a-z0-9]*)$', re.I)

# A name the source's app fills in by default: "Canacona" (a Goa town) sits on wards of Saharanpur,
# Visakhapatnam and Odisha towns. Outside the town itself it names nothing, and its state with it.
PLACEHOLDERS = {'canacona': (73.9, 14.8, 74.25, 15.2)}
# Towns whose wards name them only by their body's initials ("Gvmc": Greater Visakhapatnam Municipal
# Corporation), by code, each checked against where its wards lie; the initials stay as another spelling.
NAMED_BY_INITIALS = {'802947': 'Visakhapatnam', '802887': 'Kolhapur'}


def placeholder(r: dict) -> bool:
    """A ward whose name is a default the source app filled in, not its town's."""
    box = PLACEHOLDERS.get(re.sub(r'[^a-z]', '', html.unescape(str(r.get('ulbname') or '')).lower()))
    if not box:
        return False
    x, y = (r['xmin'] + r['xmax']) / 2, (r['ymin'] + r['ymax']) / 2
    return not (box[0] <= x <= box[2] and box[1] <= y <= box[3])


def clean_name(raw: str | None) -> str:
    """A ULB name as people say it: no kind of body, no markup, words capitalised when the source shouts."""
    s = re.sub(r'/\s*td\s*(?:&gt;|>).*$', '', str(raw or ''), flags=re.I | re.S)  # "Dholka/Td&Gt;", a table's leftovers
    s = _unescape(s)
    s = re.sub(r'\s+', ' ', s).strip()
    s = s.split(',')[0].strip()  # "Nanded Waghala City Municipal Corporation, Nanded"
    s = re.sub(rf'\)\s*(?:{"|".join(PLACEHOLDERS)})$', ')', s, flags=re.I)  # "Hinjilicut (M)Canacona"
    if re.match(r'war+d\b', s, re.I):
        return ''  # "Ward No 01": a ward's name where the town's should be
    for _ in range(3):
        before = s
        s = _TRAIL_SHORT.sub('', s).strip()
        s = _TRAIL.sub('', s).strip()
        s = _LEAD.sub('', s).strip()
        if s == before:
            break
    s = s.strip(' -,.;)(')
    if not re.search(r'[A-Za-z]', s):
        return ''  # "800120": a code where the name should be
    if s and (s.isupper() or s.islower()):
        s = ' '.join(w[:1].upper() + w[1:].lower() for w in s.split(' '))
    elif s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s


def canonical_state(raw: str | None) -> str:
    """The state or union territory a source's spelling means; '' when it names none."""
    key = re.sub(r'[^a-z]', '', str(raw or '').lower().replace('&', 'and'))
    if not key:
        return ''
    if key in _STATE_KEYS:
        return _STATE_KEYS[key]
    near = difflib.get_close_matches(key, list(_STATE_KEYS), n=1, cutoff=0.85)
    return _STATE_KEYS[near[0]] if near else ''


def _key(name: str) -> str:
    return re.sub(r'[^a-z0-9]', '', name.lower())


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    dx = (a[0] - b[0]) * 111.32 * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot(dx, (a[1] - b[1]) * 110.57)


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


_WARD_ONLY_NUMBER = re.compile(r'^(?:ward|wd|warrd|prabhag|prabag)?\s*(?:no\.?|number)?\s*[-:.]?\s*\d*\s*$', re.I)
_UNITS = 'one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|' \
    'seventeen|eighteen|nineteen'
_TENS = 'twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred'
# "One", "Twenty One", "Ward Thirty-Two": a number spelt out (Panaji's wards), not a name
_NUMBER_WORDS = re.compile(rf'^(?:ward\s*(?:no\.?)?\s*)?(?:(?:{_TENS})(?:[\s-]*(?:{_UNITS}))?|(?:{_UNITS}))$', re.I)
_WARD_NO_IN_NAME = re.compile(r'\bwa?r+d\s*(?:no\.?|number)?\s*[-:.]?\s*(\d{1,3})\b', re.I)


def _unescape(s: str) -> str:
    """Markup entities as the sources write them, any case ("&Amp;"), as text."""
    return html.unescape(re.sub(r'&(amp|gt|lt|quot);', lambda m: m.group(0).lower(), s, flags=re.I))


def ward_number(code: object, name: object) -> str:
    """A ward's number: its code when that is one to three digits, else the number its name gives ("Ward 12")."""
    c = str(code if code is not None else '').strip()
    if re.fullmatch(r'\d{1,3}', c):
        return str(int(c))
    m = _WARD_NO_IN_NAME.search(str(name or ''))
    return str(int(m.group(1))) if m else ''


def ward_name(raw: object, town: str) -> str:
    """A ward's own name, as people say it; '' when it only gives its number or its town's name."""
    s = re.sub(r'\s+', ' ', _unescape(str(raw or ''))).strip(' ,.;-')
    if (not s or not re.search(r'[A-Za-z]{2}', s) or _WARD_ONLY_NUMBER.match(s) or _NUMBER_WORDS.match(s)
            or _key(s) == _key(town)):
        return ''
    if s.isupper() or s.islower():
        s = ' '.join(w[:1].upper() + w[1:].lower() for w in s.split(' '))
    return s


def _town(group: list[dict]) -> dict | None:
    named = [r for r in group if not placeholder(r)]
    names = Counter(n for n in (clean_name(r['ulbname']) for r in named) if n)
    if not names:
        return None
    ranked = sorted(names.items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))
    name = ranked[0][0]
    aka = [n for n, c in ranked[1:] if c >= AKA_SHARE * len(group) and _key(n) != _key(name)
           and difflib.SequenceMatcher(None, _key(n), _key(name)).ratio() >= SPELLING]
    initials = NAMED_BY_INITIALS.get(str(group[0].get('ulbcode') or '').strip())
    if initials:
        name, aka = initials, [name, *aka]
    states = Counter(s for s in (canonical_state(r['statename']) for r in named) if s)
    centres = [((r['xmin'] + r['xmax']) / 2, (r['ymin'] + r['ymax']) / 2, r) for r in group]
    mid = (_median([c[0] for c in centres]), _median([c[1] for c in centres]))
    near = [r for x, y, r in centres if _km((x, y), mid) <= STRAY_KM] or group
    first = group[0]
    code = str(first.get('ulbcode') or '').strip()
    return {
        'name': name, 'aka': aka, 'state': states.most_common(1)[0][0] if states else '', 'wards': _ward_count(group),
        'mid': mid, 'ext': [min(r['xmin'] for r in near), min(r['ymin'] for r in near),
                            max(r['xmax'] for r in near), max(r['ymax'] for r in near)],
        'layer': first.get('layer', LAYER), 'members': group,
        'id': _town_id(first.get('layer', LAYER), code, name, states.most_common(1)[0][0] if states else ''),
    }


def _ward_count(rows: list[dict]) -> int:
    """A town's wards: its rows, a ward the source draws twice (same number, name and extent) once."""
    def key(r: dict) -> tuple:
        no, name = str(r.get('wardno') or '').strip(), str(r.get('wardname') or '').strip()
        return (no, name, r['xmin'], r['ymin'], r['xmax'], r['ymax']) if no or name else (id(r),)
    return len({key(r) for r in rows})


def _town_id(layer: str, code: str, name: str, state: str) -> str:
    """A town's id, stable across builds and safe in a file name: its layer's letter and its code (or name)."""
    tag = TOWN_ID_TAG.get(layer, 's')
    if re.fullmatch(r'[A-Za-z0-9]+', code):
        return f'{tag}{code.lower()}'
    return f'{tag}-{_key(name)[:24]}-{_key(state)[:6]}'


def _wards_of(town: dict) -> list[list]:
    """[number, name, w, s, e, n] for each ward of a town, once per number and name, by number."""
    seen: dict[tuple[str, str], list] = {}
    for r in town['members']:
        no = ward_number(r.get('wardno'), r.get('wardname'))
        name = ward_name(r.get('wardname'), town['name'])
        if not no and not name:
            continue
        ext = [r['xmin'], r['ymin'], r['xmax'], r['ymax']]
        w = seen.get((no, name))
        if w is None:
            seen[(no, name)] = [no, name, *ext]
        else:
            w[2:] = [min(w[2], ext[0]), min(w[3], ext[1]), max(w[4], ext[2]), max(w[5], ext[3])]
    out = [[no, name, *_outward(rest)] for no, name, *rest in seen.values()]
    return sorted(out, key=lambda w: (int(w[0]) if w[0] else 10 ** 6, w[1]))


def _outward(ext: list[float]) -> list[float]:
    w, s, e, n = ext
    return [math.floor(w * 1000) / 1000, math.floor(s * 1000) / 1000,
            math.ceil(e * 1000) / 1000, math.ceil(n * 1000) / 1000]


def _group_key(r: dict) -> tuple:
    """The town a ward row is of, before towns are merged: its layer and code, or its name and state."""
    code = str(r.get('ulbcode') or '').strip()
    layer = r.get('layer', LAYER)
    return (layer, 'c', code) if code else (layer, 'n', _key(clean_name(r['ulbname'])), canonical_state(r['statename']))


def build_towns(rows: list[dict]) -> list[dict]:
    """One entry per town: name, aka (other spellings), state, wards, bbox [w, s, e, n]; keys: the ward rows'
    towns (_group_key) it is."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[_group_key(r)].append(r)
    towns = [dict(t, keys=[k]) for k, t in ((k, _town(g)) for k, g in groups.items()) if t]
    # Two codes, one town: the same name in the same state (or none given), close together. In one layer they
    # are one town; across two layers the one with more wards is the town.
    merged: list[dict] = []
    for t in sorted(towns, key=lambda t: (-t['wards'], t['id'])):
        same = next((m for m in merged if _key(m['name']) == _key(t['name'])
                     and (not t['state'] or not m['state'] or m['state'] == t['state'])
                     and _km(m['mid'], t['mid']) <= SAME_TOWN_KM), None)
        if same is None:
            merged.append(t)
            continue
        if same['layer'] != t['layer']:
            continue
        same['members'] = same['members'] + t['members']
        same['wards'] = _ward_count(same['members'])
        same['state'] = same['state'] or t['state']
        same['ext'] = [min(same['ext'][0], t['ext'][0]), min(same['ext'][1], t['ext'][1]),
                       max(same['ext'][2], t['ext'][2]), max(same['ext'][3], t['ext'][3])]
        same['aka'] += [a for a in t['aka'] if a not in same['aka']]
        same['keys'] += t['keys']
    return [{'name': t['name'], 'aka': t['aka'], 'state': t['state'], 'wards': t['wards'], 'bbox': _outward(t['ext']),
             'layer': t['layer'], 'id': t['id'], 'ward_rows': _wards_of(t), 'keys': t['keys']} for t in merged]


def index_json(towns: list[dict], sources: dict[str, dict]) -> dict:
    """The town file: [name, state, wards, w, s, e, n, other spellings, layer (index into layers), id] per town,
    by name; and each layer's source (parquet url and rows), so a test can tell when it is out of date."""
    layers = list(sources)
    out = [[t['name'], t['state'], t['wards'], *t['bbox'], t['aka'], layers.index(t['layer']), t['id']]
           for t in sorted(towns, key=lambda t: (t['name'].lower(), t['state'], t['id']))]
    return {
        'about': 'Towns of the ward maps that hold many towns, for the search (scripts/build_town_index.py). '
                 'Generated: do not edit.',
        'layers': layers, 'sources': sources, 'towns': out,
    }


def wards_json(towns: list[dict]) -> dict:
    """The ward file: each town's wards, [number, name, w, s, e, n], by town id."""
    return {
        'about': 'Wards of the towns in town_index.json, for the search (scripts/build_town_index.py). '
                 'Generated: do not edit.',
        'towns': {t['id']: t['ward_rows'] for t in sorted(towns, key=lambda t: t['id']) if t['ward_rows']},
    }


# Localities: the names of places inside a town (a colony, a para, a neighbourhood), for the search only. Each
# answers "Krishna Nagar is in ward 23 of Kashipur" and opens the ward map on it; none is a map of its own.
MAX_LOCALITY_PARTS = 8  # a name that lists places ("Old Sc Colony, Rajakawada, Indiranagar") gives its first ones
LOCALITY_SAME_KM = 1.5  # one name this close in one town, from two sources, is one place
SOURCE_ORDER = 'swo'  # a government source's copy of a place (s, w) before OpenStreetMap's (o)
# Half the side of the box a point opens the map on, by its kind in OpenStreetMap (degrees: about 650 m, 650 m,
# 1.5 km), and the least any locality opens on, so a small one still shows the streets around it
LOCALITY_MIN_HALF = 0.006
OSM_HALF = {'microhood': LOCALITY_MIN_HALF, 'neighborhood': LOCALITY_MIN_HALF, 'macrohood': 0.015}
_NOT_A_PLACE = {'area category', 'area name', 'area', 'null', 'na', 'n a', 'other', 'others', 'residential',
                'commercial', 'primarily residential', 'primarily commercial'}
_NEAR = re.compile(r'^(?:near|nr\.?|opp\.?|opposite|behind)\s+', re.I)


def locality_names(raw: object, town: str) -> list[str]:
    """The places a locality's name says, as people say them: each one it lists, once; none for a number, a
    ward's number, its town's name or the source's filler."""
    out: list[str] = []
    for part in re.split(r'[,;|]', _unescape(str(raw or ''))):
        part = _NEAR.sub('', re.sub(r'\s+', ' ', part).strip(' .-'))
        name = ward_name(part, town)
        if (not name or len(re.sub(r'[^A-Za-z]', '', name)) < 3 or name.lower() in _NOT_A_PLACE
                or any(_key(name) == _key(x) for x in out)):
            continue
        out.append(name)
        if len(out) == MAX_LOCALITY_PARTS:
            break
    return out


def build_localities(locs: list[dict], towns: list[dict]) -> dict[str, list[list]]:
    """Each town's localities, [name, ward number, source, w, s, e, n] and, when city ward maps hold it, {map: its
    ward number there}, by name: in the town and ward whose ward (of a MULTI_TOWN map) holds it; one only a city
    ward map holds goes to that map's city, as town c-<map> (prerender gives it the town that opens the map).
    None named as a ward of its town (the ward answers it); one place from two sources once."""
    town_of = {k: t for t in towns for k in t['keys']}
    ward_keys = {t['id']: {name_key(p) for w in t['ward_rows'] if w[1] for p in [w[1], *w[1].split(',')]} for t in towns}
    found: dict[str, dict[str, list[list]]] = defaultdict(lambda: defaultdict(list))
    for r in locs:
        cities = {c['layer']: _city_ward_no(c['no']) for c in sorted(r.get('cities') or [], key=lambda c: c['layer'])}
        town = town_of.get(_group_key(r)) if r.get('layer') else None
        if town is None and not cities:
            continue
        tid, tname = (town['id'], town['name']) if town else (f'c-{next(iter(cities))}', '')
        no = ward_number(r.get('wardno'), r.get('wardname')) if town else ''
        x, y = (r['xmin'] + r['xmax']) / 2, (r['ymin'] + r['ymax']) / 2
        half = OSM_HALF.get(r.get('kind') or '', OSM_HALF['neighborhood'])
        ext = [x - half, y - half, x + half, y + half] if r['src'] == 'o' else [
            min(r['xmin'], x - LOCALITY_MIN_HALF), min(r['ymin'], y - LOCALITY_MIN_HALF),
            max(r['xmax'], x + LOCALITY_MIN_HALF), max(r['ymax'], y + LOCALITY_MIN_HALF)]
        for name in locality_names(r['name'], tname):
            k = name_key(name)
            if k in ward_keys.get(tid, ()):
                continue
            here = found[tid][k]
            near = next((e for e in here if _km((e[-2], e[-1]), (x, y)) <= LOCALITY_SAME_KM), None)
            entry = [name, no, r['src'], *_outward(ext), *([cities] if cities else []), x, y]
            if near is None:
                here.append(entry)
            elif SOURCE_ORDER.index(r['src']) < SOURCE_ORDER.index(near[2]):
                near[:] = entry
    return {tid: sorted((e[:-2] for es in by_name.values() for e in es), key=lambda e: (e[0].lower(), e[1], e[3]))
            for tid, by_name in sorted(found.items())}


def _city_ward_no(raw: object) -> str:
    """A city ward map's ward number as its map shows it: trimmed, a number without leading zeros."""
    s = str(raw if raw is not None else '').strip()
    return str(int(s)) if s.isdigit() else s


def localities_json(localities: dict[str, list[list]], wards_from: dict[str, dict], sources: dict[str, str]) -> dict:
    """The locality file: each town's localities by town id (c-<map>: a city ward map's city); every ward map they
    were placed in (wards_from: {layer: {url, rows}}, so a test can tell when one changed) and where the names
    come from."""
    return {
        'about': 'Localities of the towns in town_index.json, for the search only (scripts/build_town_index.py): '
                 '[name, ward number, source, w, s, e, n, {city ward map: its ward number} when one holds it]; '
                 'town c-<map>: a city ward map\'s city; source s Swachh Bharat Mission, w West Bengal AMRUT, '
                 'o OpenStreetMap (names (c) OpenStreetMap contributors, ODbL 1.0, via Overture Maps). '
                 'Generated: do not edit.',
        'wards_from': wards_from, 'sources': sources, 'towns': localities,
    }


def _duckdb_json(sql: str) -> list[dict]:
    out = subprocess.run(['duckdb', '-no-agent', '-json', '-c', sql], check=True, timeout=600,
                         capture_output=True, text=True).stdout
    return json.loads(out or '[]')


def _cached(name: str, query: str, refresh: bool) -> Path:
    """A query's answer (columns of a published parquet), read once into data/town-index/ (atomically, so a
    killed run leaves none)."""
    path = CACHE_DIR / f'{name}.parquet'
    if refresh or not path.exists():
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix('.part.parquet')
        log(f'reading {name}: {query[:160]}')
        subprocess.run(['duckdb', '-no-agent', '-c', "INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial; "
                        f"SET s3_region='us-west-2'; COPY ({query}) TO '{part}' (FORMAT parquet);"], check=True, timeout=1800)
        part.replace(path)
    return path


# Living Atlas: each town's map came from a different source, so its town, state, code, ward name and number sit
# in one column or another (scripts/bake_livingatlas_wards.py keeps them all as published).
LIVINGATLAS_ROW = ('coalesce(townname_1, TownName, town_name) ulbname, coalesce(state_1, State) statename, '
                   'coalesce(town_lgd_code_1, townlgdcode, Town_LGD_Code)::VARCHAR ulbcode, '
                   'coalesce(sourcewardname_1, wardname, ward_lgd_name_1, wardlgdname, Ward_LGD_Name) wardname, '
                   'coalesce(sourcewardcode_1, wardcode, SourceWardCode, ward_code)::VARCHAR wardno')


def _wb_ulbs(layers: dict[str, dict], refresh: bool) -> Path:
    """West Bengal's towns' names by code: its ward layer gives only the code."""
    return _cached('wb_amrut_ulbs_cols', f"SELECT ULB_Code, Name FROM '{layers['wb_amrut_ulbs']['parquet']['url']}'", refresh)


def read_rows(layers: dict[str, dict], refresh: bool) -> list[dict]:
    """Every ward of the MULTI_TOWN layers as {layer, ulbcode, ulbname, statename, wardname, wardno, extent}."""
    sbm = _cached('sbm_wards_cols', f"SELECT statename, ulbname, ulbcode, wardname, wardcode, xmin, ymin, xmax, ymax "
                  f"FROM '{layers['sbm_wards']['parquet']['url']}'", refresh)
    wb = _cached('wb_amrut_wards_cols', f"SELECT ULB_Code, Name, Ward_No, xmin, ymin, xmax, ymax "
                 f"FROM '{layers['wb_amrut_wards']['parquet']['url']}'", refresh)
    wbu = _wb_ulbs(layers, refresh)
    rows = [dict(r, layer='sbm_wards', wardno=r.pop('wardcode')) for r in _duckdb_json(f"SELECT * FROM '{sbm}'")]
    la = _cached('livingatlas_wards_cols', f"SELECT {LIVINGATLAS_ROW}, xmin, ymin, xmax, ymax "
                 f"FROM '{layers['livingatlas_wards']['parquet']['url']}'", refresh)
    rows += [dict(r, layer='livingatlas_wards') for r in _duckdb_json(f"SELECT * FROM '{la}'")]
    rows += [dict(r, layer='wb_amrut_wards', statename='West Bengal') for r in _duckdb_json(
        f"SELECT w.ULB_Code ulbcode, u.Name ulbname, w.Name wardname, w.Ward_No wardno, w.xmin, w.ymin, w.xmax, w.ymax "
        f"FROM '{wb}' w LEFT JOIN (SELECT DISTINCT ULB_Code, Name FROM '{wbu}') u USING (ULB_Code)")]
    return rows


# Where the locality names come from. The two government files are DataMeet's copies, released by ramSeraph
# (CC0, credit the source); OpenStreetMap's neighbourhoods come through an Overture Maps release, pinned so a
# second run reads the same names.
URBAN = 'https://github.com/ramSeraph/indian_admin_boundaries/releases/download/urban'
LOCALITY_SOURCES = {'sbm_areas': f'{URBAN}/SBM_Areas.parquet', 'wb_amrut_localities': f'{URBAN}/WB_AMRUT_Localities.parquet'}
OVERTURE_RELEASE = '2026-12-16.0'
OVERTURE_DIVISIONS = f's3://overturemaps-us-west-2/release/{OVERTURE_RELEASE}/theme=divisions/type=division/*'
# A polygon's point inside it; its box's middle when the polygon is broken (rings that do not close).
_INSIDE = ("coalesce(try(ST_PointOnSurface(geometry)), "
           "ST_Point((bbox.xmin + bbox.xmax) / 2, (bbox.ymin + bbox.ymax) / 2))")


def read_localities(layers: dict[str, dict], refresh: bool) -> list[dict]:
    """Every locality with the ward (of a MULTI_TOWN layer) its point lies in, as build_localities reads them:
    {src, name, kind, layer, ulbcode, ulbname, statename, wardno, wardname, xmin, ymin, xmax, ymax}."""
    sbm = _cached('sbm_wards_geom', f"SELECT ulbcode, ulbname, statename, wardcode, wardname, geometry "
                  f"FROM '{layers['sbm_wards']['parquet']['url']}'", refresh)
    wb = _cached('wb_amrut_wards_geom', f"SELECT ULB_Code, Name, Ward_No, geometry "
                 f"FROM '{layers['wb_amrut_wards']['parquet']['url']}'", refresh)
    wbu = _wb_ulbs(layers, False)  # read_rows has read it (again, with --refresh)
    areas = _cached('sbm_areas_names', f"SELECT areaname name, {_INSIDE} p, bbox.* FROM '{LOCALITY_SOURCES['sbm_areas']}'",
                    refresh)
    wbl = _cached('wb_amrut_localities_names', f"SELECT Locality name, {_INSIDE} p, bbox.* "
                  f"FROM '{LOCALITY_SOURCES['wb_amrut_localities']}'", refresh)
    osm = _cached(f'osm_neighbourhoods_{OVERTURE_RELEASE}',
                  f"SELECT names.primary name, subtype kind, geometry p FROM read_parquet('{OVERTURE_DIVISIONS}', "
                  "hive_partitioning=1) WHERE country = 'IN' AND subtype IN ('neighborhood', 'macrohood', 'microhood') "
                  "AND names.primary IS NOT NULL", refresh)
    la = _cached('livingatlas_wards_geom', f"SELECT {LIVINGATLAS_ROW}, geometry "
                 f"FROM '{layers['livingatlas_wards']['parquet']['url']}'", refresh)
    cities = ' UNION ALL '.join(f"SELECT '{lid}' layer, no, g FROM '{path}'" for lid, path in
                                _city_maps(layers, refresh).items()) or "SELECT '' layer, '' no, NULL::GEOMETRY g"
    ok = "try(ST_Intersects(geometry, ST_Point(0, 0))) IS NOT NULL"  # a ward whose shape GEOS cannot read is left out
    return _duckdb_json(f"""INSTALL spatial; LOAD spatial;
        CREATE TEMP TABLE wards AS
          SELECT 'sbm_wards' layer, ulbcode, ulbname, statename, wardcode::VARCHAR wardno, wardname, geometry g
            FROM '{sbm}' WHERE {ok}
          UNION ALL
          SELECT 'wb_amrut_wards', w.ULB_Code, u.Name, 'West Bengal', w.Ward_No::VARCHAR, w.Name, w.geometry
            FROM '{wb}' w LEFT JOIN (SELECT DISTINCT ULB_Code, Name FROM '{wbu}') u USING (ULB_Code) WHERE {ok}
          UNION ALL
          SELECT 'livingatlas_wards', ulbcode, ulbname, statename, wardno, wardname, geometry FROM '{la}' WHERE {ok};
        CREATE TEMP TABLE city AS SELECT * FROM ({cities}) WHERE try(ST_Intersects(g, ST_Point(0, 0))) IS NOT NULL;
        CREATE TEMP TABLE locs AS
          SELECT row_number() OVER () rid, * FROM (
            SELECT 's' src, name, '' kind, p, xmin, ymin, xmax, ymax FROM '{areas}'
            UNION ALL SELECT 'w', name, '', p, xmin, ymin, xmax, ymax FROM '{wbl}'
            UNION ALL SELECT 'o', name, kind, p, ST_X(p), ST_Y(p), ST_X(p), ST_Y(p) FROM '{osm}')
          WHERE name IS NOT NULL AND trim(name) <> '';
        CREATE TEMP TABLE m AS
          SELECT l.rid, w.layer, w.ulbcode, w.ulbname, w.statename, w.wardno, w.wardname
            FROM locs l JOIN wards w ON ST_Intersects(w.g, l.p)
            QUALIFY row_number() OVER (PARTITION BY l.rid ORDER BY w.layer, w.ulbcode, w.wardno) = 1;
        CREATE TEMP TABLE c AS
          SELECT l.rid, list({{'layer': c.layer, 'no': c.no}} ORDER BY c.layer, c.no) cities
            FROM locs l JOIN city c ON ST_Intersects(c.g, l.p) GROUP BY l.rid;
        SELECT l.src, l.name, l.kind, m.layer, m.ulbcode, m.ulbname, m.statename, m.wardno, m.wardname,
               c.cities, l.xmin, l.ymin, l.xmax, l.ymax
          FROM locs l LEFT JOIN m USING (rid) LEFT JOIN c USING (rid)
          WHERE m.rid IS NOT NULL OR c.rid IS NOT NULL
          ORDER BY l.rid""")


def city_map_ids(layers: dict[str, dict]) -> list[str]:
    """The city ward maps (wards_<city>) a locality is also placed in, for the ward number its map shows."""
    return sorted(lid for lid, lyr in layers.items() if lid.startswith('wards_') and (lyr.get('parquet') or {}).get('url'))


def _city_maps(layers: dict[str, dict], refresh: bool) -> dict[str, Path]:
    """Each city ward map's wards: the number its own map shows (the ward-index sidecar's numberCol, read with
    its numberFrom pattern when the number sits in a name) and the shape, cached by the parquet's name."""
    out = {}
    for lid in city_map_ids(layers):
        url = layers[lid]['parquet']['url']
        side = ROOT / 'web' / 'public' / 'ward-index' / f'{lid}.json'
        meta = json.loads(side.read_text()) if side.exists() else {}
        col = meta.get('numberCol')
        no = 'NULL' if not col else (f"""regexp_extract("{col}"::VARCHAR, '{meta["numberFrom"].replace("'", "''")}', 1, 'i')"""
                                     if meta.get('numberFrom') else f'"{col}"::VARCHAR')
        local = CACHE_DIR / 'maps' / Path(url).name  # its content-versioned name: a re-bake is a new file
        if refresh or not local.exists():
            download(url, local)
        geom = 'geometry' if 'geometry' in _columns(local) else 'geom'
        # through WKB: the maps tag their coordinates differently (EPSG:4326, EPSG:4979, OGC:CRS84), all lon/lat
        out[lid] = _cached(f'city_{local.stem.replace(".", "_")}',
                           f"SELECT {no} no, ST_GeomFromWKB(ST_AsWKB({geom})) g FROM '{local}'", refresh)
    return out


def _columns(path: Path) -> list[str]:
    return [r['column_name'] for r in _duckdb_json(f"DESCRIBE SELECT * FROM '{path}'")]


def _write(path: Path, data: dict) -> None:
    body = (json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n').encode()
    if path.exists() and path.read_bytes() == body:
        log(f'{path.relative_to(ROOT)} unchanged')
        return
    write_atomic(path, body)
    log(f'wrote {path.relative_to(ROOT)}: {len(body) / 1024:.0f} KB')


def main(argv: list[str]) -> int:
    layers = {l['id']: l for l in json.loads(CATALOG.read_text())['layers']}
    rows = read_rows(layers, '--refresh' in argv)
    log(f'{len(rows):,} wards read')
    towns = build_towns(rows)
    sources = {lid: {'url': layers[lid]['parquet']['url'], 'rows': layers[lid]['rows']} for lid in MULTI_TOWN}
    log(f'{len(towns):,} towns, {sum(len(t["ward_rows"]) for t in towns):,} wards with a number or a name')
    _write(OUT, index_json(towns, sources))
    _write(WARDS_OUT, wards_json(towns))
    locs = read_localities(layers, '--refresh' in argv)
    localities = build_localities(locs, towns)
    log(f'{len(locs):,} localities inside a ward; {sum(map(len, localities.values())):,} names in '
        f'{len(localities):,} towns')
    placed_in = {**sources, **{lid: {'url': layers[lid]['parquet']['url'], 'rows': layers[lid]['rows']}
                               for lid in city_map_ids(layers)}}
    _write(LOCALITIES_OUT, localities_json(localities, placed_in, {
        **LOCALITY_SOURCES, 'osm': f'OpenStreetMap neighbourhoods via Overture Maps {OVERTURE_RELEASE}'}))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
