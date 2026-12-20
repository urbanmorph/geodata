"""
Build shared/town_index.json: every town of the all-India ward map (sbm_wards) once, with its state, ward
count and extent, for the search. "Panaji" was not found because the search reads layer titles and tags, not
the towns inside a layer; with this index the layer search finds the ward map by any of its towns (site, API
and MCP), and the home search answers "Panaji, Goa: 31 wards" with a link that opens the map on the town.

The layer itself is not changed (its rows stay as published). The index is a reading of it:
  - a town is its ULB code (ulbcode); rows without one group by name and state;
  - its name is the one most of its wards carry, cleaned of the kind of body ("(M Cl)", "Nagar Panchayat",
    "Municipal Council") and of stray markup; other spellings that many of its wards share are kept for search;
  - its state is the one most of its wards carry, spelt right ("Andhra Pradhesh", "Telanagana");
  - its extent leaves out wards whose centre lies far from the town's (a ward filed under the wrong town);
  - two codes with one name in one place (Pernem, "Pernem Municipal Council") are one town.

Reads only the name, code, state and extent columns of the published parquet, cached in data/town-index/
(the parquet itself lives in R2, so the cache can always be rebuilt from it); a second run with the same
parquet changes nothing.

Usage:
    python3 scripts/build_town_index.py            # build (downloads the columns once)
    python3 scripts/build_town_index.py --refresh  # read the parquet again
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
from pipeline import log, write_atomic  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / 'catalog.json'
OUT = ROOT / 'shared' / 'town_index.json'
CACHE = ROOT / 'data' / 'town-index' / 'sbm_wards_cols.parquet'
LAYER = 'sbm_wards'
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
_LEAD = re.compile(rf'^(?:{_KIND_RE}|(?:np|npp|mc)\b)\s*', re.I)
_TRAIL = re.compile(rf'\s*(?:{_KIND_RE})$', re.I)
# Short forms at the end: "Halol (M)", "Batala(Mcl)", "Jhalawar(M.Council", "Mundervan NP", "Mandvi_S".
_TRAIL_SHORT = re.compile(r'\s*(?:\([^)]*\)*|\b(?:np|npp|npc|nac|mc|mcl|m cl|cmc|tmc|m\.?\s*corp)\b\.?|_[a-z0-9]*)$', re.I)

# A name the source's app fills in by default: "Canacona" (a Goa town) sits on wards of Saharanpur,
# Visakhapatnam and Odisha towns. Outside the town itself it names nothing, and its state with it.
PLACEHOLDERS = {'canacona': (73.9, 14.8, 74.25, 15.2)}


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
    s = html.unescape(s)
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
    key = re.sub(r'[^a-z]', '', str(raw or '').lower())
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


def _town(group: list[dict]) -> dict | None:
    named = [r for r in group if not placeholder(r)]
    names = Counter(n for n in (clean_name(r['ulbname']) for r in named) if n)
    if not names:
        return None
    ranked = sorted(names.items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))
    name = ranked[0][0]
    aka = [n for n, c in ranked[1:] if c >= AKA_SHARE * len(group) and _key(n) != _key(name)
           and difflib.SequenceMatcher(None, _key(n), _key(name)).ratio() >= SPELLING]
    states = Counter(s for s in (canonical_state(r['statename']) for r in named) if s)
    centres = [((r['xmin'] + r['xmax']) / 2, (r['ymin'] + r['ymax']) / 2, r) for r in group]
    mid = (_median([c[0] for c in centres]), _median([c[1] for c in centres]))
    near = [r for x, y, r in centres if _km((x, y), mid) <= STRAY_KM] or group
    return {
        'name': name, 'aka': aka, 'state': states.most_common(1)[0][0] if states else '', 'wards': len(group),
        'mid': mid, 'ext': [min(r['xmin'] for r in near), min(r['ymin'] for r in near),
                            max(r['xmax'] for r in near), max(r['ymax'] for r in near)],
    }


def _outward(ext: list[float]) -> list[float]:
    w, s, e, n = ext
    return [math.floor(w * 1000) / 1000, math.floor(s * 1000) / 1000,
            math.ceil(e * 1000) / 1000, math.ceil(n * 1000) / 1000]


def build_towns(rows: list[dict]) -> list[dict]:
    """One entry per town: name, aka (other spellings), state, wards, bbox [w, s, e, n]."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        code = str(r.get('ulbcode') or '').strip()
        groups[('c', code) if code else ('n', _key(clean_name(r['ulbname'])), canonical_state(r['statename']))].append(r)
    towns = [t for t in (_town(g) for g in groups.values()) if t]
    # Two codes, one town: the same name in the same state (or none given), close together.
    merged: list[dict] = []
    for t in sorted(towns, key=lambda t: -t['wards']):
        same = next((m for m in merged if _key(m['name']) == _key(t['name'])
                     and (not t['state'] or not m['state'] or m['state'] == t['state'])
                     and _km(m['mid'], t['mid']) <= SAME_TOWN_KM), None)
        if same is None:
            merged.append(t)
            continue
        same['wards'] += t['wards']
        same['state'] = same['state'] or t['state']
        same['ext'] = [min(same['ext'][0], t['ext'][0]), min(same['ext'][1], t['ext'][1]),
                       max(same['ext'][2], t['ext'][2]), max(same['ext'][3], t['ext'][3])]
        same['aka'] += [a for a in t['aka'] if a not in same['aka']]
    return [{'name': t['name'], 'aka': t['aka'], 'state': t['state'], 'wards': t['wards'], 'bbox': _outward(t['ext'])}
            for t in merged]


def index_json(towns: list[dict], source: str, rows: int) -> dict:
    """The file: [name, state, wards, w, s, e, n] per town (and its other spellings, when it has any), by name."""
    out = []
    for t in sorted(towns, key=lambda t: (t['name'].lower(), t['state'])):
        entry = [t['name'], t['state'], t['wards'], *t['bbox']]
        if t['aka']:
            entry.append(t['aka'])
        out.append(entry)
    return {
        'about': 'Towns of the all-India ward map, for the search (scripts/build_town_index.py). Generated: do not edit.',
        'layer': LAYER, 'source': source, 'rows': rows, 'towns': out,
    }


def read_rows(url: str, refresh: bool) -> list[dict]:
    if refresh or not CACHE.exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        part = CACHE.with_suffix('.part.parquet')
        log(f'reading the name, code, state and extent columns of {url}')
        sql = (f"INSTALL httpfs; LOAD httpfs; COPY (SELECT statename, ulbname, ulbcode, xmin, ymin, xmax, ymax "
               f"FROM '{url}') TO '{part}' (FORMAT parquet);")
        subprocess.run(['duckdb', '-no-agent', '-c', sql], check=True, timeout=600)
        part.replace(CACHE)
    out = subprocess.run(['duckdb', '-no-agent', '-json', '-c', f"SELECT * FROM '{CACHE}'"],
                         check=True, timeout=300, capture_output=True, text=True).stdout
    return json.loads(out or '[]')


def main(argv: list[str]) -> int:
    layer = next(l for l in json.loads(CATALOG.read_text())['layers'] if l['id'] == LAYER)
    url = layer['parquet']['url']
    rows = read_rows(url, '--refresh' in argv)
    log(f'{len(rows):,} wards read')
    towns = build_towns(rows)
    data = (json.dumps(index_json(towns, url, len(rows)), ensure_ascii=False, separators=(',', ':')) + '\n').encode()
    if OUT.exists() and OUT.read_bytes() == data:
        log(f'{OUT.relative_to(ROOT)} unchanged ({len(towns):,} towns)')
        return 0
    write_atomic(OUT, data)
    log(f'wrote {OUT.relative_to(ROOT)}: {len(towns):,} towns, {len(data) / 1024:.0f} KB')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
