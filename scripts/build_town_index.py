"""
Build the towns and wards the search reads, from the ward maps that hold many towns (MULTI_TOWN: the all-India
ward map sbm_wards and West Bengal's wb_amrut_wards):

  shared/town_index.json  every town once, with its state, ward count and extent. The layer search finds a ward
                          map by any of its towns (site, API and MCP); the home search answers "Panaji, Goa:
                          31 wards" with a link that opens the map on the town.
  shared/town_wards.json  each town's wards: number, name and extent. The home search answers a ward by its name
                          ("Chamunda Vihar is ward 12 in Kashipur") or its number ("ward 12 panaji").

The layers themselves are not changed (their rows stay as published). The index is a reading of them:
  - a town is its ULB code; rows without one group by name and state;
  - its name is the one most of its wards carry, cleaned of the kind of body ("(M Cl)", "Nagar Panchayat",
    "Municipal Council") and of stray markup; other spellings that many of its wards share are kept for search;
  - its state is the one most of its wards carry, spelt right ("Andhra Pradhesh", "Telanagana");
  - its extent leaves out wards whose centre lies far from the town's (a ward filed under the wrong town);
  - two codes with one name in one place (Pernem, "Pernem Municipal Council") are one town; a town in two of
    the layers is the one with more wards;
  - a ward's name is left out when it only says its number ("Ward 12") or its town's name.

Reads only the name, code, state, ward and extent columns of each published parquet, cached in data/town-index/
(the parquets live in R2, so the cache can always be rebuilt from them); a second run with the same parquets
changes nothing. web/tests/ward-search-coverage.test.ts fails when a layer here changes and this has not been
run again.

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
from pipeline import log, write_atomic  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / 'catalog.json'
OUT = ROOT / 'shared' / 'town_index.json'
WARDS_OUT = ROOT / 'shared' / 'town_wards.json'
CACHE_DIR = ROOT / 'data' / 'town-index'
# The ward maps that hold many towns, and how to read a town, its state and each ward from them.
MULTI_TOWN = ('sbm_wards', 'wb_amrut_wards')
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


_WARD_ONLY_NUMBER = re.compile(r'^(?:ward|wd|warrd)?\s*(?:no\.?|number)?\s*[-:.]?\s*\d*\s*$', re.I)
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
    states = Counter(s for s in (canonical_state(r['statename']) for r in named) if s)
    centres = [((r['xmin'] + r['xmax']) / 2, (r['ymin'] + r['ymax']) / 2, r) for r in group]
    mid = (_median([c[0] for c in centres]), _median([c[1] for c in centres]))
    near = [r for x, y, r in centres if _km((x, y), mid) <= STRAY_KM] or group
    first = group[0]
    code = str(first.get('ulbcode') or '').strip()
    return {
        'name': name, 'aka': aka, 'state': states.most_common(1)[0][0] if states else '', 'wards': len(group),
        'mid': mid, 'ext': [min(r['xmin'] for r in near), min(r['ymin'] for r in near),
                            max(r['xmax'] for r in near), max(r['ymax'] for r in near)],
        'layer': first.get('layer', LAYER), 'members': group,
        'id': _town_id(first.get('layer', LAYER), code, name, states.most_common(1)[0][0] if states else ''),
    }


def _town_id(layer: str, code: str, name: str, state: str) -> str:
    """A town's id, stable across builds and safe in a file name: its layer's letter and its code (or name)."""
    tag = 'w' if layer == 'wb_amrut_wards' else 's'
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


def build_towns(rows: list[dict]) -> list[dict]:
    """One entry per town: name, aka (other spellings), state, wards, bbox [w, s, e, n]."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        code = str(r.get('ulbcode') or '').strip()
        layer = r.get('layer', LAYER)
        key = (layer, 'c', code) if code else (layer, 'n', _key(clean_name(r['ulbname'])), canonical_state(r['statename']))
        groups[key].append(r)
    towns = [t for t in (_town(g) for g in groups.values()) if t]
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
        same['wards'] += t['wards']
        same['members'] = same['members'] + t['members']
        same['state'] = same['state'] or t['state']
        same['ext'] = [min(same['ext'][0], t['ext'][0]), min(same['ext'][1], t['ext'][1]),
                       max(same['ext'][2], t['ext'][2]), max(same['ext'][3], t['ext'][3])]
        same['aka'] += [a for a in t['aka'] if a not in same['aka']]
    return [{'name': t['name'], 'aka': t['aka'], 'state': t['state'], 'wards': t['wards'], 'bbox': _outward(t['ext']),
             'layer': t['layer'], 'id': t['id'], 'ward_rows': _wards_of(t)} for t in merged]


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


def _duckdb_json(sql: str) -> list[dict]:
    out = subprocess.run(['duckdb', '-no-agent', '-json', '-c', sql], check=True, timeout=600,
                         capture_output=True, text=True).stdout
    return json.loads(out or '[]')


def _cached(name: str, url: str, columns: str, refresh: bool) -> Path:
    """The columns of a published parquet, read once into data/town-index/ (atomically, so a killed run leaves none)."""
    path = CACHE_DIR / f'{name}.parquet'
    if refresh or not path.exists():
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix('.part.parquet')
        log(f'reading {columns} of {url}')
        subprocess.run(['duckdb', '-no-agent', '-c', f"INSTALL httpfs; LOAD httpfs; COPY (SELECT {columns} FROM '{url}') "
                        f"TO '{part}' (FORMAT parquet);"], check=True, timeout=900)
        part.replace(path)
    return path


def read_rows(layers: dict[str, dict], refresh: bool) -> list[dict]:
    """Every ward of the MULTI_TOWN layers as {layer, ulbcode, ulbname, statename, wardname, wardno, extent}."""
    sbm = _cached('sbm_wards_cols', layers['sbm_wards']['parquet']['url'],
                  'statename, ulbname, ulbcode, wardname, wardcode, xmin, ymin, xmax, ymax', refresh)
    wb = _cached('wb_amrut_wards_cols', layers['wb_amrut_wards']['parquet']['url'],
                 'ULB_Code, Name, Ward_No, xmin, ymin, xmax, ymax', refresh)
    wbu = _cached('wb_amrut_ulbs_cols', layers['wb_amrut_ulbs']['parquet']['url'], 'ULB_Code, Name', refresh)
    rows = [dict(r, layer='sbm_wards', wardno=r.pop('wardcode')) for r in _duckdb_json(f"SELECT * FROM '{sbm}'")]
    rows += [dict(r, layer='wb_amrut_wards', statename='West Bengal') for r in _duckdb_json(
        f"SELECT w.ULB_Code ulbcode, u.Name ulbname, w.Name wardname, w.Ward_No wardno, w.xmin, w.ymin, w.xmax, w.ymax "
        f"FROM '{wb}' w LEFT JOIN (SELECT DISTINCT ULB_Code, Name FROM '{wbu}') u USING (ULB_Code)")]
    return rows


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
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
