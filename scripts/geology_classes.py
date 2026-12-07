"""Plain rock classes for GSI's lithology wording, and plain eras for its ages.

GSI's 1:50,000 lithology map describes its 360,622 units in 2,201 different
wordings ("GRANITE GNEISS", "GREY HORNBLENDE BIOTITE GRANITE", "HB-BIO GRNT,
GRANDIORT,..."), with spelling drift between sheets. bharatlas groups them
into the classes below so a district can be summed by rock. The grouping is
bharatlas's, not GSI's legend; GSI's own wording is kept beside the class.

How a wording is classed (classify): abbreviations are expanded, parentheses
dropped, and the text cut into parts at commas, slashes, '&', '+', 'with',
'and', 'or'. The first part that names a rock decides: within it the last
rock word wins, the head of the phrase ("granite gneiss" is a gneiss,
"gneissic granite" a granite), except that laterite, banded iron formation and
charnockite win wherever they appear. A wording that names no rock is 'other'.

The reviewed result lives in scripts/geology_lithology_classes.csv (one row per
wording; OVERRIDES below records every hand correction). The district bake
reads only that file and stops on a wording it does not list, so a new GSI
release cannot slip unclassed rock through.

Run to (re)write the lookup from the source parquet files:
    python3 scripts/geology_classes.py <lithology_50k.parquet> <geology_2m.parquet>
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

LOOKUP = Path(__file__).resolve().parent / 'geology_lithology_classes.csv'

# slug -> (label, cover type). Cover type: bedrock; cover (loose sediment or
# ice over the rock); cap (a weathering crust on rock); water; none (no data).
CLASSES: dict[str, tuple[str, str]] = {
    'sediment': ('Alluvium and other loose sediment', 'cover'),
    'laterite': ('Laterite and bauxite', 'cap'),
    'clastic': ('Sandstone, shale and conglomerate', 'bedrock'),
    'carbonate': ('Limestone, dolomite and marble', 'bedrock'),
    'basalt': ('Basalt', 'bedrock'),
    'volcanic': ('Other volcanic rocks', 'bedrock'),
    'granite': ('Granite and related rocks', 'bedrock'),
    'mafic_intrusive': ('Gabbro, dolerite and ultramafic rocks', 'bedrock'),
    'gneiss': ('Gneiss and migmatite', 'bedrock'),
    'schist': ('Schist, phyllite and slate', 'bedrock'),
    'quartzite': ('Quartzite, chert and quartz veins', 'bedrock'),
    'charnockite': ('Charnockite, khondalite and granulite', 'bedrock'),
    'metabasic': ('Amphibolite and metavolcanic rocks', 'bedrock'),
    'bif': ('Banded iron formation', 'bedrock'),
    'other': ('Other rocks', 'bedrock'),
    'unnamed': ('Rock type not named (undivided formations)', 'bedrock'),
    'ice': ('Glacier and permafrost', 'cover'),
    'water': ('Water', 'water'),
    'not_mapped': ('Not mapped', 'none'),
    'outside_india': ('Outside India', 'none'),
}

# Hand corrections after review: wording (as GSI writes it) -> class.
OVERRIDES: dict[str, str] = {}

ABBREVIATIONS = [
    (r'\bSST\b', 'SANDSTONE'), (r'\bGRNT\b', 'GRANITE'), (r'\bGRANDIORT\b', 'GRANODIORITE'),
    (r'\bDIORT\b', 'DIORITE'), (r'\bLMPRO\b', 'LAMPROPHYRE'), (r'\bLST\b', 'LIMESTONE'),
    (r'\b(QTZITE|QRTZITE|QTZTE|QZTE)\b', 'QUARTZITE'), (r'\bBHQ\b', 'BANDED HAEMATITE QUARTZITE'),
    (r'\bBMQ\b', 'BANDED MAGNETITE QUARTZITE'), (r'\bBHJ\b', 'BANDED HAEMATITE JASPER'),
    (r'\bBIF\b', 'BANDED IRON FORMATION'),
]

# Checked against the whole wording first.
WHOLE: list[tuple[str, str]] = [
    (r'^UNMAPPED|^NOT MAPPED|^UNSURVEYED', 'not_mapped'),
    (r'^(WATER|RIVER|TANK|LAKE|RESERVOIR|SEA|CREEK|POND|BACKWATER)S?\b', 'water'),
    (r'^(BANGLADESH|NEPAL|BHUTAN|PAKISTAN|CHINA|MYANMAR|BURMA|SRI LANKA)\b', 'outside_india'),
    (r'PERMAFROST|GLACIER|\bICE\b|\bSNOW', 'ice'),
]

# Rock words, most specific first (a longer word is tried before the word it
# contains). The three marked strong win anywhere in a part.
STRONG = {'laterite', 'bif', 'charnockite'}
WORDS: list[tuple[str, str]] = [
    (r'LATERIT\w*|BAUXIT\w*|DURICRUST', 'laterite'),
    (r'BANDED (HAEMATITE|HEMATITE|MAGNETITE|IRON)\w*|IRON FORMATION|\bBH[QJ]\b|\bBMQ\b|FERRUGINOUS CHERT', 'bif'),
    (r'CHARNOCKIT\w*|ENDERBIT\w*|GRANULITE\w*|KHONDALIT\w*|LEPTYNIT\w*', 'charnockite'),
    (r'META-? ?(SUB)?(GR[EA]YWACKE|ARKOSE|SEDIMENT|PELITE|ARGILLITE|SILTSTONE|SANDSTONE|SHALE)\w*', 'schist'),
    (r'BASIC METALAVA\w*|PYRIBOLIT\w*|META ?BASITE|META-? ?(BASALT|BASIC|VOLCANIC|ANDESITE|DOLERITE)\w*'
     r'|AMPHIBOLIT\w*|GREENSTONE\w*|METAVOLCANIC\w*|HORNBLENDITE\w*', 'metabasic'),
    (r'META-? ?(GABBRO|ULTRAMAFI|PYROXENITE)\w*|BASIC TO ULTRA ?BASIC\w*|BASIC (SILL|ROCK|INTRUSIVE)\w*', 'mafic_intrusive'),
    (r'BASIC FLOWS?|THOLEIIT\w*|\w*TRAPPEAN\w*|DECCAN|HAWAIIT\w*|MUGEARIT\w*|PICRIT\w*', 'basalt'),
    (r'QUARTZ ?(VEIN|REEF)S?|VEIN QUARTZ|QUARTZITE\w*|ORTHOQUARTZITE|CHERT\w*|JASPER\w*', 'quartzite'),
    (r'JASPIL+IT\w*|QUARTZ MAGNETITE ROCK|IRON ORE|MAGNETITE LENSE?', 'bif'),
    (r'SANDSTONE\w*|SHALE\w*|SILTSTONE\w*|MUDSTONE\w*|CLAYSTONE\w*|CONGLOMERATE\w*|ARKOS\w*'
     r'|GR[EA]YWACKE\w*|\bGRITS?\b|GRITTY|ARGILLITE\w*|BRECCIA\w*|TILLITE\w*|DIAMICTITE\w*|DIMICTITE\w*|\bCOAL\b|LIGNITE'
     r'|ARENITE\w*|RHYTHMITE\w*|FLYSCH|MOLASSE|WACKE', 'clastic'),
    (r'LIMESTONE\w*|DOLOMITE\b|DOLOMITES\b|DOLOSTONE|MARBLE\w*|CHALK|TRAVERTINE|\bTUFA\b|\bMARL\w*'
     r'|CARBONATE ROCK|PHOSPHORIT\w*|CALC TUFF?A', 'carbonate'),
    (r'BASALT\w*|\bTRAPS?\b|\bLAVAS?\b', 'basalt'),
    (r'RHYOLIT\w*|ANDESIT\w*|DACIT\w*|\bTUFFS?\b|TUFFACEOUS|TRACHYT\w*|VOLCANIC\w*|AGGLOMERATE\w*'
     r'|IGNIMBRIT\w*|FELSITE\w*|PYROCLAST\w*|PORPHYRY|PITCHSTONE|PHONOLIT\w*|OBSIDIAN|DELLENIT\w*|PORCELLANIT\w*|NEPHELINIT\w*',
     'volcanic'),
    (r'GRANIT\w*|GRANODIORIT\w*|TONALIT\w*|TRONDHJEMIT\w*|DIORIT\w*|SYENIT\w*|MONZONIT\w*|PEGMATIT\w*'
     r'|APLIT\w*|ADAMELLIT\w*|GRANOPHYR\w*|\bTTG\b', 'granite'),
    (r'DOLERIT\w*|GABBR\w*|NORITE\w*|ULTRAMAFIC\w*|ULTRABASIC\w*|PERIDOTIT\w*|DUNIT\w*|PYROXENIT\w*'
     r'|SERPENTIN\w*|ANORTHOSIT\w*|LAMPROPHYR\w*|KIMBERLIT\w*|EPIDIORIT\w*|\bDYKES?\b|MAFIC\w*|ULTRAMAFIT\w*|LHERZOLIT\w*'
     r'|H[AE]R[TZ]+BURGIT\w*|WEBSTERIT\w*|TROCTOLIT\w*|OPHIOLIT\w*|APPINIT\w*', 'mafic_intrusive'),
    (r'GNEISS\w*|MIGMATIT\w*|BASEMENT COMPLEX', 'gneiss'),
    (r'SCHIST\w*|PHYLLIT\w*|SLATE\w*|PELITE\w*|HORNFELS\w*|CALC[- ]?SILICATE\w*|METASEDIMENT\w*|MYLONIT\w*', 'schist'),
    (r'ALLUVI\w*|\bSANDS?\b|\bSILTS?\b|SILTY|\bCLAYS?\b|CLAYEY|\bKANKAR\b|CALICHE|GRAVEL\w*|PEBBLE\w*|BOULDER\w*'
     r'|MORAINE\w*|SCREE|HILLWASH|HILL WASH|COLLUVI\w*|\bDUNES?\b|\bSOILS?\b|\bMUD\b|SEDIMENTS?\b|LOAM\w*'
     r'|TALUS|CALCRETE|ROCK FRAGMENTS|SHELL BED|FAN DEPOSIT\w*|GLACIAL|FLUVIAL|AEOLIAN|LACUSTRINE|COASTAL', 'sediment'),
]
_WORD_RE = re.compile('|'.join(f'(?P<g{i}>{pat})' for i, (pat, _) in enumerate(WORDS)))
_PARTS = re.compile(r'[,;/&+]|\bWITH\b|\bAND\b|\bOR\b|\bINTERBEDDED\b|\bINTERCALAT\w*\b')


def normalise(text: str) -> str:
    t = re.sub(r'\([^)]*\)', ' ', text.upper())
    for pat, rep in ABBREVIATIONS:
        t = re.sub(pat, rep, t)
    return re.sub(r'\s+', ' ', t).strip()


def _classes_in(part: str) -> list[str]:
    return [WORDS[int(m.lastgroup[1:])][1] for m in _WORD_RE.finditer(part)]


def classify(text: str | None) -> str:
    """The class slug for one GSI wording (see the module notes)."""
    if text is None or not text.strip():
        return 'other'
    if text in OVERRIDES:
        return OVERRIDES[text]
    t = normalise(text)
    for pat, cls in WHOLE:
        if re.search(pat, t):
            return cls
    for part in _PARTS.split(t):
        found = _classes_in(part)
        if found:
            strong = [c for c in found if c in STRONG]
            return strong[0] if strong else found[-1]
    return 'other'


# ── ages ───────────────────────────────────────────────────────────────

ERAS = ['Archaean', 'Palaeoproterozoic', 'Mesoproterozoic', 'Neoproterozoic', 'Palaeozoic', 'Mesozoic',
        'Tertiary', 'Quaternary']
_E = {e: i for i, e in enumerate(ERAS)}
# Age words, most specific first -> (oldest era, youngest era, name for that span).
AGE_WORDS: list[tuple[str, tuple[int, int, str]]] = [
    (r'PALA?EOPROTEROZOIC', (_E['Palaeoproterozoic'],) * 2 + ('Palaeoproterozoic',)),
    (r'MESOPROTEROZOIC', (_E['Mesoproterozoic'],) * 2 + ('Mesoproterozoic',)),
    (r'NEO ?PROTE\w*ZOIC', (_E['Neoproterozoic'],) * 2 + ('Neoproterozoic',)),
    (r'PROTEROZOIC', (_E['Palaeoproterozoic'], _E['Neoproterozoic'], 'Proterozoic')),
    (r'ARCHA?EAN', (_E['Archaean'],) * 2 + ('Archaean',)),
    (r'CAMBRIAN|ORDOVICIAN|SILURIAN|DEVONIAN|CARBONIFEROUS|PERMIAN|PALA?EOZOIC',
     (_E['Palaeozoic'],) * 2 + ('Palaeozoic',)),
    (r'TRIASSIC|JURASSIC|CRETACEOUS|MESOZOIC', (_E['Mesozoic'],) * 2 + ('Mesozoic',)),
    (r'PALA?EOCENE|EOCENE|OLIGOCENE|MIOCENE|PLIOCENE|TERTIARY|PALA?EOGENE|NEOGENE',
     (_E['Tertiary'],) * 2 + ('Tertiary',)),
    (r'PLEISTOCENE|HOLOCENE|MEGHALAYAN|QUATERNARY|RECENT', (_E['Quaternary'],) * 2 + ('Quaternary',)),
    (r'CENOZOIC', (_E['Tertiary'], _E['Quaternary'], 'Cenozoic')),
]
_AGE_RE = re.compile('|'.join(f'(?P<a{i}>{pat})' for i, (pat, _) in enumerate(AGE_WORDS)))


def era(age: str | None) -> str | None:
    """A plain era, or 'X to Y' for a range, for one GSI age wording; None when
    the wording names no age."""
    if not age:
        return None
    spans = [AGE_WORDS[int(m.lastgroup[1:])][1] for m in _AGE_RE.finditer(age.upper())]
    if not spans:
        return None
    old = min(spans, key=lambda s: s[0])
    young = max(spans, key=lambda s: s[1])
    return old[2] if old[2] == young[2] else f'{old[2]} to {young[2]}'


# ── the lookup file ────────────────────────────────────────────────────

def class_2m(text: str, overlay_km2: dict[str, float]) -> tuple[str, str]:
    """(class, basis) for a unit of the 1:2M map. Most of its units are named
    by group ("BHANDER Gp."), not rock: those take the class the 1:50,000 map
    shows most inside the unit (overlay_km2: class -> km2 of 1:50k rock in it)."""
    cls = classify(text)
    if cls == 'other':   # the 1:2M map names its rock in brackets: "SIMLIPAL Gp.(SIMLIPAL LAVA)"
        cls = classify(text.replace('(', ', ').replace(')', ' '))
    if cls != 'other':
        return cls, 'wording'
    if not overlay_km2:
        return 'unnamed', 'no 1:50,000 overlap'
    top = max(overlay_km2, key=overlay_km2.get)
    return top, f'overlay: {round(100 * overlay_km2[top] / sum(overlay_km2.values()))}% of its area on the 1:50,000 map'


def write_lookup(rows, out: Path = LOOKUP) -> None:
    """Write the lookup for `rows`: wordings, (source, wording) pairs, or
    (source, wording, class, basis) rows."""
    with out.open('w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['source', 'source_text', 'rock_class', 'basis'])
        for r in rows:
            r = r if isinstance(r, tuple) else ('', r)
            w.writerow(r if len(r) == 4 else (*r, classify(r[1]), 'wording'))


def read_lookup(path: Path = LOOKUP) -> dict[tuple[str, str], str]:
    """(source, wording) -> class, from the reviewed file, the wording without
    trailing whitespace (GSI ends a few wordings with a line break, which a CSV
    round trip does not keep). Raises ValueError on a class this module does
    not define."""
    out: dict[tuple[str, str], str] = {}
    with path.open(newline='') as f:
        for r in csv.DictReader(f):
            if r['rock_class'] not in CLASSES:
                raise ValueError(f'{path.name}: unknown rock class {r["rock_class"]!r} for {r["source_text"]!r}')
            out[(r['source'], r['source_text'].rstrip())] = r['rock_class']
    return out


OVERLAY_SQL = """
WITH lk AS (SELECT * FROM (VALUES {values}) t(text, cls)),
l AS (SELECT lk.cls, ST_MakeValid(geometry) g, bbox FROM read_parquet('{lith}') JOIN lk ON lk.text = lithologic
      WHERE lk.cls NOT IN ('not_mapped', 'outside_india', 'water')),
m AS (SELECT index_, ST_MakeValid(geometry) g, bbox FROM read_parquet('{geo2m}') WHERE index_ IS NOT NULL)
SELECT m.index_, l.cls, sum(ST_Area_Spheroid(ST_Intersection(m.g, l.g))) / 1e6
FROM m JOIN l ON l.bbox.xmin <= m.bbox.xmax AND l.bbox.xmax >= m.bbox.xmin
             AND l.bbox.ymin <= m.bbox.ymax AND l.bbox.ymax >= m.bbox.ymin
WHERE ST_Intersects(m.g, l.g)
GROUP BY ALL
"""


def main(argv: list[str]) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import pipeline
    lith, geo2m = argv
    con = pipeline.make_con()
    rows = [('1:50k', t) for (t,) in con.execute(
        f"SELECT DISTINCT lithologic FROM read_parquet('{lith}') WHERE lithologic IS NOT NULL ORDER BY 1").fetchall()]
    values = ', '.join("('{}', '{}')".format(t.replace("'", "''"), classify(t)) for _, t in rows)
    overlay: dict[str, dict[str, float]] = {}
    for unit, cls, km2 in con.execute(OVERLAY_SQL.format(values=values, lith=lith, geo2m=geo2m)).fetchall():
        overlay.setdefault(unit, {})[cls] = km2
    units = [t for (t,) in con.execute(
        f"SELECT DISTINCT index_ FROM read_parquet('{geo2m}') WHERE index_ IS NOT NULL ORDER BY 1").fetchall()]
    write_lookup(rows + [('1:2M', u, *class_2m(u, overlay.get(u, {}))) for u in units])
    print(f'wrote {LOOKUP} ({len(rows) + len(units)} wordings)', flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])
