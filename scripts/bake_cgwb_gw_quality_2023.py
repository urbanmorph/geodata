#!/usr/bin/env python3
"""
Bake gw_quality_cgwb_2023: groundwater quality in CGWB's monitoring wells, pre-monsoon 2023, unconfined
aquifers, one point per sample, from the Central Ground Water Board's well-wise table.

Source: "Ground Water Quality of Unconfined Aquifers, Central Ground Water Board (CGWB), 2023", a 200-page
PDF exported from Excel ("Final NHS PRE 2023-24.xlsx"), linked from https://cgwb.gov.in/en/ground-water-quality.
CGWB's website policy lets its material be reproduced free of charge with the source prominently
acknowledged, so the layer is CC-BY-4.0 credited to CGWB.

Parsing: `pdftotext -bbox` gives every word with its box (the pages are rotated; poppler hands back the
upright coordinates). Each page must carry the same two-line header at the same place, or the parse stops.
A line that starts with a serial number is a row; its words go to the column whose cell holds them (the
text columns by where the word starts, the number columns by the nearest header). A location too long for
its cell wraps onto a line of its own 5.2 pt below the row; that line joins the row's Location. Anything
else (a missing or doubled cell, a stray line) is reported, never guessed, and the bake refuses a parse with
problems or with serials that are not exactly 1..N.

The layer: every row and column as printed, plus pdf_page (where the row is in the PDF) and location_check. A column whose
every value is a number or "-" (not analysed) becomes a number, "-" empty; any other column keeps its text
as printed. The Longitude and Latitude columns stay as printed; the point is location_fix's checked point
(the printed one, or a certain fix that lands in the stated state), and location_check says which.

Usage:
    python3 -P -u scripts/bake_cgwb_gw_quality_2023.py pull       # the PDF, once, md5-pinned
    python3 -P -u scripts/bake_cgwb_gw_quality_2023.py parse      # rows.json + the checks (cached by md5)
    python3 -P -u scripts/bake_cgwb_gw_quality_2023.py bake
    python3 -P -u scripts/bake_cgwb_gw_quality_2023.py upload     # md5-skip uploads to R2 (owner's go-ahead)
    python3 -P -u scripts/bake_cgwb_gw_quality_2023.py upload_sources   # mirror the PDF under source/ (md5-skip)
    python3 -P -u scripts/bake_cgwb_gw_quality_2023.py register   # patch catalog + manifest
"""
from __future__ import annotations

import html
import json
import math
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import location_fix  # noqa: E402
import pipeline  # noqa: E402
from pipeline import log, make_con  # noqa: E402

PDF_URL = 'https://cgwb.gov.in/sites/default/files/inline-files/final_nhs-wq_pre_2023_compressed.pdf'
PDF_NAME = 'final_nhs-wq_pre_2023_compressed.pdf'
SOURCE_PAGE = 'https://cgwb.gov.in/en/ground-water-quality'
POLICY_URL = 'https://cgwb.gov.in/en/website-policies'
LAYER_ID = 'gw_quality_cgwb_2023'
LEVEL = LAYER_ID
CATEGORY = 'water'
BASENAME = 'CGWB_GW_Quality_2023'
R2_PREFIX = 'water/gw-quality-cgwb-2023'
RAW = pipeline.work_dir('cgwb_gw_quality_2023', 'CGWB_GW_QUALITY_WORK')
CATALOG = ROOT / 'catalog.json'
MANIFEST = ROOT / 'scripts' / 'external-ingested.json'
SUMMARY = ROOT / 'data' / f'{LAYER_ID}.summary.json'
EXT = pipeline.ALL_FORMATS
SOURCE = 'CGWB'
LICENCE = 'CC-BY-4.0'
CREDIT = {'name': 'Central Ground Water Board (CGWB)', 'url': SOURCE_PAGE}      # the layer's own credit
ATTRIBUTION = {'name': 'Central Ground Water Board', 'url': 'https://cgwb.gov.in/'}  # shared 'CGWB' source
TAGS = ['groundwater quality', 'groundwater quality 2023', 'water quality', 'fluoride', 'arsenic', 'uranium',
        'nitrate', 'iron', 'chloride', 'salinity', 'hardness', 'pH', 'electrical conductivity', 'CGWB',
        'monitoring wells', 'pre-monsoon', 'drinking water quality', 'water contamination']

# ── the table's layout ───────────────────────────────────────────────────────

# Column name (both header lines, as printed) -> the header words on line 1 that sit over it.
HEADER_WORDS = [
    ('S. No.', ['S.', 'No.']), ('State', ['State']), ('District', ['District']), ('Location', ['Location']),
    ('Longitude', ['Longitude']), ('Latitude', ['Latitude']), ('Year', ['Year']), ('pH', ['pH']),
    ('EC (µS/cm at 25 °C)', ['EC', '(µS/cm', 'at']), ('CO3 (mg/L)', ['CO3', '(mg/L)']), ('HCO3 (mg/L)', ['HCO3']),
    ('Cl (mg/L)', ['Cl', '(mg/L)']), ('F (mg/L)', ['F', '(mg/L)']), ('SO4 (mg/L)', ['SO4']),
    ('NO3 (mg/L)', ['NO3']), ('PO4 (mg/L)', ['PO4']), ('Total Hardness (mg/L)', ['Total', 'Hardness']),
    ('Ca (mg/L)', ['Ca', '(mg/L)']), ('Mg (mg/L)', ['Mg', '(mg/L)']), ('Na (mg/L)', ['Na', '(mg/L)']),
    ('K (mg/L)', ['K', '(mg/L)']), ('Fe (ppm)', ['Fe', '(ppm)']), ('As (ppb)', ['As', '(ppb)']),
    ('U (ppb)', ['U', '(ppb)'])]
COLUMNS = [c for c, _ in HEADER_WORDS]
TEXT_COLUMNS = COLUMNS[:4]
NUMBER_COLUMNS = COLUMNS[4:]
HEADER_LINE1 = [w for _, ws in HEADER_WORDS for w in ws]
HEADER_LINE2 = ['25', '°C)', '(mg/L)', '(mg/L)', '(mg/L)', '(mg/L)', '(mg/L)']
# Where line 1's header words start on page 1; every page must match within HEADER_TOLERANCE.
HEADER_X0 = [53.3, 58.2, 90.8, 148.1, 211.7, 258.4, 285.4, 311.5, 335.2, 349.7, 356.5, 371.2, 377.4, 386.9, 405.8,
             423.8, 429.0, 445.7, 449.3, 470.8, 491.8, 513.0, 530.2, 541.0, 563.4, 569.8, 584.2, 591.2, 605.6,
             612.0, 627.8, 631.9, 648.6, 654.5, 670.2, 676.3, 692.4, 696.5]
HEADER_TOLERANCE = 1.0
# Text cells are left-aligned: a word belongs to the last text column whose cell starts at or before it.
TEXT_CELL_X0 = {'S. No.': 0.0, 'State': 66.0, 'District': 125.0, 'Location': 185.0}
TEXT_END = 256.0          # words centred left of this are in a text column; Longitude starts at 257 or later
WORD_GAP = 3.0           # words of one cell are closer than this; cells are further apart
WRAP_DY = (4.5, 5.6)      # a wrapped location line sits this far below its row (5.2 pt in the PDF)
LINE_TOLERANCE = 0.3      # words whose tops differ by less than this share a line
NA = '-'                  # the table's "not analysed"

WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="[\d.]+">(.*?)</word>')


def read_bbox(text: str) -> list[list[tuple[float, float, float, str]]]:
    """`pdftotext -bbox` output -> per page, its words as (x0, y0, x1, text), text unescaped."""
    return [[(float(m[1]), float(m[2]), float(m[3]), html.unescape(m[4])) for m in WORD.finditer(page)]
            for page in text.split('<page ')[1:]]


def lines_of(words) -> list[tuple[float, list]]:
    """Words grouped into lines by their top, each line left to right, lines top to bottom."""
    lines: list[tuple[float, list]] = []
    for w in sorted(words, key=lambda w: (w[1], w[0])):
        if lines and w[1] - lines[-1][0] < LINE_TOLERANCE:
            lines[-1][1].append(w)
        else:
            lines.append((w[1], [w]))
    return [(y, sorted(ws)) for y, ws in lines]


def _is_row(line: list) -> bool:
    first = line[0]
    return first[3].isdigit() and first[0] < TEXT_CELL_X0['State']


def _check_header(header: list[list], page: int) -> dict[str, float]:
    """The page's header lines must be the expected words at the expected places. Returns each number
    column's centre (from its header words) for assigning the row's numbers."""
    line1 = header[-2] if len(header) >= 2 else []
    line2 = header[-1] if len(header) >= 2 else []
    got1 = [w[3] for w in line1]
    got2 = sorted(w[3] for w in line2)
    if got1 != HEADER_LINE1 or got2 != sorted(HEADER_LINE2):
        raise ValueError(f'page {page}: the header reads {got1} / {got2}, not the expected header')
    moved = [(w[3], w[0]) for w, x in zip(line1, HEADER_X0) if abs(w[0] - x) > HEADER_TOLERANCE]
    if moved:
        raise ValueError(f'page {page}: header words moved {moved}: check the layout before parsing')
    centres, i = {}, 0
    for col, ws in HEADER_WORDS:
        span = line1[i:i + len(ws)]
        i += len(ws)
        centres[col] = (span[0][0] + span[-1][2]) / 2
    return {c: centres[c] for c in NUMBER_COLUMNS}


def _text_column(x0: float) -> str:
    return [c for c in TEXT_COLUMNS if x0 >= TEXT_CELL_X0[c]][-1]


def _cells(line: list, centres: dict[str, float]) -> dict[str, list]:
    cells: dict[str, list] = defaultdict(list)
    for w in line:
        x0, _, x1, _ = w
        col = _text_column(x0) if (x0 + x1) / 2 < TEXT_END else \
            min(centres, key=lambda c: abs(centres[c] - (x0 + x1) / 2))
        cells[col].append(w)
    return cells


def _is_wrap(ws: list) -> bool:
    """A line whose every word sits in the District or Location cell: a wrapped cell's second line."""
    return all(w[0] >= TEXT_CELL_X0['District'] and (w[0] + w[2]) / 2 < TEXT_END for w in ws)


def _read_row(ws: list, centres: dict[str, float], page: int, problems: list, notes: list) -> dict:
    cells = _cells(ws, centres)
    row = {c: ' '.join(w[3] for w in cells.get(c, [])) for c in COLUMNS}
    where = f'page {page} serial {row["S. No."]}'
    for c in COLUMNS:
        got = cells.get(c, [])
        if not got:
            notes.append(f'{where}: {c} is blank')
        elif c in NUMBER_COLUMNS and len(got) > 1:
            if any(b[0] - a[2] > WORD_GAP for a, b in zip(got, got[1:])):
                problems.append(f'{where}: {c} holds words from apart {[w[3] for w in got]}')
            else:
                notes.append(f'{where}: {c} is {row[c]!r}')
    return {**row, 'pdf_page': page}


def parse_page(words, page: int) -> tuple[list[dict], list[str], list[str]]:
    """One page's rows (every column as printed, plus pdf_page), its problems (the bake refuses them) and its
    notes (blank cells and number cells of more than one word, as printed). A wrapped District or Location
    line joins the row above it; any other line that is neither title, header nor row is a problem."""
    lines = lines_of(words)
    first_row = next((i for i, (_, ws) in enumerate(lines) if _is_row(ws)), None)
    if first_row is None:
        raise ValueError(f'page {page}: no rows')
    centres = _check_header([ws for _, ws in lines[:first_row]], page)
    rows: list[dict] = []
    problems: list[str] = []
    notes: list[str] = []
    last_y = None
    for y, ws in lines[first_row:]:
        if _is_row(ws):
            rows.append(_read_row(ws, centres, page, problems, notes))
            last_y = y
        elif last_y is not None and WRAP_DY[0] <= y - last_y <= WRAP_DY[1] and _is_wrap(ws):
            for col, got in _cells(ws, centres).items():
                rows[-1][col] = ' '.join([rows[-1][col]] * bool(rows[-1][col]) + [w[3] for w in got])
            last_y = None            # a third line would not be the row's
        elif not ' '.join(w[3] for w in ws).startswith('https://cgwb.gov.in'):   # the last page's footer link
            problems.append(f'page {page} y={y:.1f}: a line that is not a row: {" ".join(w[3] for w in ws)!r}')
    return rows, problems, notes


def parse_document(text: str) -> tuple[list[dict], list[str], list[str]]:
    rows: list[dict] = []
    problems: list[str] = []
    notes: list[str] = []
    for n, words in enumerate(read_bbox(text), 1):
        got, bad, noted = parse_page(words, n)
        rows += got
        problems += bad
        notes += noted
    return rows, problems, notes


def check_serials(rows: list[dict]) -> dict:
    """The serials must run 1..N once each: the count, the range, and any gap or repeat, exactly."""
    serials = [int(r['S. No.']) for r in rows]
    seen = Counter(serials)
    first, last = min(serials), max(serials)
    return {'rows': len(rows), 'first': first, 'last': last,
            'gaps': [s for s in range(1, last + 1) if s not in seen],
            'duplicates': sorted(s for s, n in seen.items() if n > 1)}


# ── pull ─────────────────────────────────────────────────────────────────────

def pull(raw: Path, download: Callable[[str, Path], None], now: str | None = None) -> dict:
    """The PDF, fetched once into its own folder (raw/source: downloaded files stay apart from code). The
    record keeps its pulled_at while the md5 is the same."""
    path = raw / 'source' / PDF_NAME
    if not path.exists():
        download(PDF_URL, path)
    if pipeline.read_head(path, 5) != b'%PDF-':
        raise ValueError(f'{path} is not a PDF: the link may have moved; check {SOURCE_PAGE}')
    got = {'url': PDF_URL, 'md5': pipeline.file_md5(path), 'bytes': path.stat().st_size, 'path': str(path)}
    return pipeline.save_pull_record(raw / 'pull.json', got, now, stable=lambda r: r['md5'])


def upload_sources(pdf: Path | None = None, s3=None, put: Callable | None = None) -> list[str]:
    """Mirror the PDF to R2 under <prefix>/source/ (md5-versioned name; a re-run skips it)."""
    pdf = pdf or RAW / 'source' / PDF_NAME
    return pipeline.mirror_sources([(pdf, '')], R2_PREFIX, s3, put)


# ── parse (cached by the PDF's md5) ──────────────────────────────────────────

def parse(raw: Path = RAW) -> dict:
    """rows.json and checks.json under raw/parse/<md5>: a second run with the same PDF reads them back."""
    got = json.loads((raw / 'pull.json').read_text())
    out = raw / 'parse' / got['md5'][:12]
    bbox = pipeline.cached(out / 'words.bbox.html', lambda part: pipeline.run(
        ['pdftotext', '-bbox', got['path'], str(part)], timeout=600))
    rows_path, checks_path = out / 'rows.json', out / 'checks.json'
    if not (rows_path.exists() and checks_path.exists()):
        log(f'parsing {bbox}')
        rows, problems, notes = parse_document(bbox.read_text())
        checks = {**check_serials(rows), 'problems': problems, 'notes': notes,
                  'states': dict(Counter(r['State'] for r in rows).most_common())}
        pipeline.write_json(rows_path, rows)
        pipeline.write_json(checks_path, checks)
    checks = json.loads(checks_path.read_text())
    log(json.dumps({k: v for k, v in checks.items() if k not in ('states', 'notes')}, ensure_ascii=False))
    log(f'{len(checks["notes"])} notes (blank or multi-word cells) in {checks_path}')
    return {'rows_path': str(rows_path), 'checks': checks}


def refuse_bad_parse(checks: dict) -> None:
    if checks['problems'] or checks['gaps'] or checks['duplicates'] or checks['first'] != 1 \
            or checks['rows'] != checks['last']:
        raise ValueError(f'the parse is not clean: {len(checks["problems"])} problems, gaps {checks["gaps"]}, '
                         f'duplicates {checks["duplicates"]}, {checks["rows"]} rows to serial {checks["last"]}')


# ── bake ─────────────────────────────────────────────────────────────────────

def _is_number(v: str) -> bool:
    try:
        return '_' not in v and math.isfinite(float(v))       # float('1_0') is 10
    except ValueError:
        return False


def column_types(rows: list[dict]) -> dict[str, str]:
    """Number columns whose every value is a number, NA or blank: BIGINT if all whole, else DOUBLE."""
    types = {}
    for c in NUMBER_COLUMNS + ['S. No.']:
        vals = [r[c] for r in rows if r[c] not in (NA, '')]
        if vals and all(_is_number(v) for v in vals):
            types[c] = 'BIGINT' if all(float(v).is_integer() and '.' not in v for v in vals) else 'DOUBLE'
    return types


def build_table(con, rows: list[dict], out: Path, places: location_fix.Places | None = None) -> dict:
    """Every row, the columns in printed order plus pdf_page and location_check, typed by column_types (a blank
    cell is empty). The Longitude and Latitude columns stay as printed; the point is location_fix's checked
    point: the printed one, or a certain fix (a swap, a lost tens digit, degrees-minutes-seconds text such as
    two Udupi wells' "74 41 25") that lands in the stated state. Returns the location summary."""
    types = column_types(rows)
    rows = [dict(r) for r in rows]
    located = location_fix.locate_records(rows, places or location_fix.load_places(CATALOG), 'Latitude',
                                          'Longitude', 'State', 'District')
    ndjson = out.with_suffix('.ndjson')
    ndjson.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows))
    con.execute('INSTALL spatial; LOAD spatial;')
    schema = ('{' + ', '.join(f"'{c}': 'VARCHAR'" for c in COLUMNS) + ", 'pdf_page': 'INTEGER', "
              "'location_check': 'VARCHAR', '__x': 'DOUBLE', '__y': 'DOUBLE'}")

    def sel(c: str) -> str:
        q = f'"{c}"'
        if c in types:
            return f"(CASE WHEN {q} IN ('{NA}', '') THEN NULL ELSE {q} END)::{types[c]} AS {q}"
        return f"NULLIF({q}, '') AS {q}"
    point = 'CASE WHEN __x IS NULL OR __y IS NULL THEN NULL ELSE ST_Point(__x, __y) END AS geometry'
    con.execute(f"""COPY (SELECT {', '.join(sel(c) for c in COLUMNS)}, pdf_page, location_check, {point}
                          FROM read_json('{ndjson}', format = 'newline_delimited', columns = {schema}))
                    TO '{out}' (FORMAT PARQUET)""")
    ndjson.unlink()
    return located


TILE_FIELDS = ('S. No.', 'State', 'District', 'Location', 'pH', 'EC (µS/cm at 25 °C)', 'F (mg/L)', 'NO3 (mg/L)',
               'Fe (ppm)', 'As (ppb)', 'U (ppb)', 'location_check')


def bake(out_dir: Path | None = None) -> dict:
    import tempfile

    import bake_formats

    got = json.loads((RAW / 'pull.json').read_text())
    parsed = parse(RAW)
    refuse_bad_parse(parsed['checks'])
    rows = json.loads(Path(parsed['rows_path']).read_text())
    out_dir = out_dir or SPEC.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    path = pipeline.layer_paths(out_dir, BASENAME, EXT)
    with tempfile.TemporaryDirectory(prefix='cgwb_gwq_') as tmp:
        table = Path(tmp) / 'wells.parquet'
        log(f'building the table from {len(rows)} rows')
        located = build_table(make_con(), rows, table)
        n, prop_cols = pipeline.rebake_flatten_bbox(table, path['parquet'])
    con = make_con()
    states = dict(con.execute(f"""SELECT State, count(*) FROM '{path['parquet']}' GROUP BY 1
                                  ORDER BY 2 DESC, 1""").fetchall())
    log(f'{n} rows in {len(states)} states; location_check: {located["counts"]}')
    files = bake_formats.write_all_formats(con, path, LAYER_ID, prop_cols, TILE_FIELDS)
    summary = {'rows': n, 'states': states, 'location': located, 'pull': got, **files}
    pipeline.write_json(SUMMARY, summary)
    log(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary


# ── register ─────────────────────────────────────────────────────────────────

def description() -> str:
    return ('Groundwater quality in Central Ground Water Board monitoring wells, pre-monsoon 2023, unconfined '
            'aquifers: pH, conductivity, major ions, fluoride, nitrate, iron, arsenic and uranium, one point per '
            'sample. Newer than the Bhuvan groundwater quality layers beside it, which hold state drinking-water '
            'source tests from mostly 2009 to 2016.')


def notes(summ: dict) -> str:
    return ('From CGWB\'s well-wise table "Ground Water Quality of Unconfined Aquifers, Central Ground Water '
            'Board (CGWB), 2023", a 200-page PDF; CGWB\'s website policy allows reproduction with the source '
            f'acknowledged. Every row and column is as published, read from the PDF and checked: {summ["rows"]:,} '
            f'rows, one for each serial number 1 to {summ["rows"]:,}. Units are those in the column names: mg/L for '
            'the ions, µS/cm at 25 °C for EC, ppm for iron, ppb (micrograms per litre) for arsenic and uranium. A '
            '"-" in the table means not analysed and is empty here; several States report only some parameters '
            '(Odisha mostly only iron, arsenic and uranium). PO4 stays text because it also holds "BDL" and '
            '"#REF!". A long location or district wraps onto a second line that the PDF hides under the next row; '
            'that text is kept with its own row. pdf_page is the PDF page the row is on. Some wells share a '
            'coordinate, as published. ' + location_fix.note(summ['location'], 'Latitude', 'Longitude') + ' '
            'These are CGWB\'s own 2023 samples; the older Bhuvan layers gw_quality_premonsoon and '
            'gw_quality_postmonsoon hold state drinking-water source tests, mostly 2009 to 2016, at many more '
            'places.')


def catalog_entry(summ: dict, prev: dict, r2_public: str) -> dict:
    from populate_refresh import refresh_block
    from populate_source_check import override
    names, sizes, got = summ['names'], summ['sizes'], summ['pull']
    entry = {'id': LAYER_ID, 'level': LEVEL, 'source': SOURCE, 'rows': summ['rows'],
             **pipeline.format_blocks(EXT, names, sizes, f'{r2_public}/{R2_PREFIX}')}
    entry.update({'licence': LICENCE, 'attribution': {'primary': dict(CREDIT), 'publisher': None},
                  'category': CATEGORY, 'provenance': 'curated', 'notes': notes(summ), 'tags': TAGS,
                  'fetched_at': got['pulled_at'],
                  # the http check fingerprints the PDF's headers, not its md5: the first check records them
                  'source_check': {**override(LAYER_ID), 'fingerprint': None,
                                   'checked_at': got['pulled_at'], 'changed_at': None}})
    entry['refresh'] = refresh_block(entry, prev, got['pulled_at'])
    return entry


SPEC = pipeline.LayerSpec(LAYER_ID, 'Groundwater quality, CGWB wells (pre-monsoon 2023)', 'samples', description(),
                          CATEGORY, SOURCE, LICENCE, ATTRIBUTION, BASENAME, R2_PREFIX, TAGS, level=LEVEL,
                          source_url=PDF_URL, source_org='Central Ground Water Board (CGWB)', as_built=True)


def register(catalog_path: Path = CATALOG, manifest_path: Path = MANIFEST,
             summary_path: Path = SUMMARY, r2_public: str | None = None) -> None:
    """Patch catalog.json + the manifest in place (never rebuild). Idempotent."""
    def row(summ: dict, _r2: str) -> dict:
        return SPEC.manifest_row(summ, notes(summ), version={'source_version': f'md5 {summ["pull"]["md5"]}'})
    SPEC.register(catalog_entry, row, catalog_path, manifest_path, summary_path, r2_public)


def main() -> None:
    pipeline.run_cli(SPEC, {
        'pull': lambda a: log(json.dumps(pull(RAW, lambda url, dest: pipeline.download(url, dest)), indent=2)),
        'parse': lambda a: parse(RAW), 'bake': lambda a: bake(), 'upload_sources': lambda a: log(upload_sources()),
        'register': lambda a: register()}, doc=__doc__)


if __name__ == '__main__':
    main()
