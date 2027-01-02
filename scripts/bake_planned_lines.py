#!/usr/bin/env python3
"""planned_transmission_lines: inter-state lines planned, being built and lately finished, checked with official reports.

The routes are the Ministry of Power's on PM GatiShakti (collected by ramSeraph, March 2026). Their status goes out of
date, so every line is looked up in the latest monthly reports of the Central Electricity Authority (CEA) and
CTUIL and in CTUIL's bidding calendar. The map's own columns are kept as they are; what the reports say is in new ones.

  fetch     the map's routes (the PDF reports are put in the raw/reports folder by hand: their links change)
  reports   read the PDF reports into scripts/ists_official.csv (needs pdfplumber; the CSV is committed and reviewed)
  review    list the lines with no official row, with the nearest names
  bake, upload, register

A line that CEA lists as being built and the map lacks is drawn as a straight line when both its ends are known from
official points (ists_stations.csv, ists_straight_lines.csv) and the reported length fits the distance between them.

scripts/ists_reviewed_matches.csv holds the matches a person made by reading both names: gid, the official name, why.
"""
from __future__ import annotations

import calendar
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ists_lines as il  # noqa: E402
import pipeline  # noqa: E402
import survey_layers as sl  # noqa: E402
from pipeline import log  # noqa: E402

LAYER_ID = 'planned_transmission_lines'
WORK = pipeline.work_dir(LAYER_ID, 'PLANNED_LINES_WORK')
RAW = WORK / 'raw'
OFFICIAL = HERE / 'ists_official.csv'
REVIEWED = HERE / 'ists_reviewed_matches.csv'
STATIONS, STRAIGHT = HERE / 'ists_stations.csv', HERE / 'ists_straight_lines.csv'
ROUTES_URL = ('https://github.com/ramSeraph/indian_power_infra/releases/download/power-lines/'
              'GatiShakti_Power_Transmission_Lines.parquet')
ROUTES = RAW / 'GatiShakti_Power_Transmission_Lines.parquet'
CEA_PAGE = ('https://cea.nic.in/reports/dashboardView?headingId=107&subHeadingId=1003&subSubHeadingId=10053'
            '&title=Transmission+Schemes&lang=en')
CTUIL_PAGE = 'https://ctuil.in/rtmtbcb'
PROGRESS = ['towers_planned', 'foundations_done', 'towers_erected', 'ckm_strung']      # CEA's columns 10 to 13
COLUMNS = ['report', 'page', 'name', 'status', 'ckm', 'agency', 'due_first', 'due_now', 'finished', *PROGRESS]
PARTS = ' || '               # between the names of a line that the reports list in parts
LINE = re.compile(r'lilo|\bline\b|d/?c|s/?c', re.I)
NOT_A_LINE = re.compile(r'^\W*(ext\b|extn|extension (at|of .*s/s)|establish|'
                        r'augment|creation|installation|provision|\d+ ?(no|x\b)|statcom)'
                        r'|^(?!.*(d/?c|s/?c|lilo)).*\bbays?\b', re.I)
# CEA clears the length of a line that is done and says so in the last column
DONE = re.compile(r'^(tl|tx\.? ?line|line)?\s*(charged|completed)\b|^deemed cod|second circuit charged', re.I)
# the whole project, not one stretch of its wires ("Stringing on hold (9 kms)")
HALTED = re.compile(r'\b(work|project kept|bidding\W*) ?on hold|^on hold|tsa has been terminated|deferred indefinitely'
                    r'|de-notified', re.I)
GARBLED = {'PPSac.hora PS': 'Pachora PS', 'IRCaTghs.anesda': 'Raghanesda', 'bMuos rreenaac tPoSr.': 'Morena PS',
           'fDuitsucroen)nection': 'Disconnection', 'b±o5t0h0 s kuVbs HtaVtioDnCs': '±500 kV HVDC', 'ePnodint PW*': 'Point PW*',
           'BPhuass Se e-c2t i:o Kn-oIIlh)apur': 'Kolhapur'}


def number(text: str) -> float | None:
    t = (text or '').replace(',', '').strip()
    return float(t) if re.fullmatch(r'\d+(\.\d+)?', t) else None


def line_name(text: str) -> str | None:
    """The line a cell names; None for a bay, a reactor or a substation. Names the PDF's fonts break are put right."""
    for broken, whole in GARBLED.items():
        text = text.replace(broken, whole)
    return text if LINE.search(text) and not NOT_A_LINE.search(text) else None


def cea_building(page: int, r: list[str], report: str) -> dict | None:
    """A line's row in CEA's under-construction report: no serial number (that is the scheme's), 17 columns."""
    if len(r) != 17 or r[0] or not (name := line_name(r[1])):
        return None
    done = number(r[3]) is None and DONE.search(r[16])
    status = il.COMMISSIONED if done else il.STOPPED if HALTED.search(r[16]) else il.BUILDING
    return dict(report=report, page=page, name=name, status=status, ckm=number(r[3]),
                agency=r[2], due_first=il.month(r[7]), due_now=None if done else il.month(r[8]), finished=None,
                **{c: number(x) for c, x in zip(PROGRESS, r[9:13])})


def cea_finished(page: int, r: list[str], report: str) -> dict | None:
    if len(r) != 10 or r[0] or not (name := line_name(r[1])) or number(r[3]) is None:
        return None
    return dict(report=report, page=page, name=name, status=il.COMMISSIONED, ckm=number(r[3]), agency=r[2],
                due_first=il.month(r[8]), due_now=None, finished=il.month(r[9]))


def ctuil_status(page: int, r: list[str], report: str) -> dict | None:
    """A transmission line (TL) in CTUIL's status report; only the word Completed alone says it is finished."""
    if 'TL' not in r or r.index('TL') == 0:
        return None
    i = r.index('TL')
    dates = [m for x in r[i + 1:] if (m := il.month(x))]
    done = any(x.lower() == 'completed' for x in r[i + 1:])
    halted = any(HALTED.search(x) for x in r[i + 1:])
    return dict(report=report, page=page, name=r[i - 1], ckm=None,
                status=il.COMMISSIONED if done else il.STOPPED if halted else il.BUILDING,
                agency=r[-2], due_first=dates[0] if dates else None,
                due_now=None if done or len(dates) < 2 else dates[-1], finished=None)


def with_remarks(rows: list[tuple[int, list[str]]]) -> list[tuple[int, list[str]]]:
    """The calendar's rows, each with its scheme's remark: a scheme goes on over the page without its number."""
    out, remark = [], ''
    for page, r in rows:
        if r[0].startswith('Sr'):
            continue
        remark = r[-1] if r[0] else r[-1] or remark
        out.append((page, [*r[:-1], remark]))
    return out


def bidding(page: int, r: list[str], report: str) -> list[dict]:
    """The lines named in a scheme of the bidding calendar, one bullet each."""
    scope = max(r, key=len, default='')
    status = il.STOPPED if HALTED.search(r[-1]) else il.BIDDING
    return [dict(report=report, page=page, name=sl.tidy(part), status=status, ckm=None, agency=None, due_first=None,
                 due_now=None, finished=None)
            for part in re.split(r'[•]|\uf0b7', scope)[1:]
            if LINE.search(part) and not re.match(r'\s*(\d|establish|augment|installation)', part, re.I)]


def newest(pdfs: list[Path]) -> list[Path]:
    """The latest month of each report: 'CEA bid lines finished 2026-11.pdf' over '... 2026-10.pdf'."""
    return sorted({p.stem.rsplit(' ', 1)[0]: p for p in sorted(pdfs)}.values())


def still_stopped(rows: list[dict], earlier: list[dict]) -> list[dict]:
    """The stopped schemes of an earlier calendar that no newer paper names: a scheme that is dropped leaves the calendar."""
    def key(r):
        return il.official_row(name=r['name'], status=r['status'], source='')['key']
    known = {key(r) for r in rows}
    return [r for r in earlier if r['status'] == il.STOPPED and key(r) not in known]


def read_reports() -> None:
    rows: list[dict] = []
    for pdf in newest(list(RAW.glob('reports/*.pdf'))):
        stem = pdf.stem
        kind = (cea_finished if 'finished' in stem else cea_building if stem.startswith('CEA') else
                bidding if 'bidding' in stem else ctuil_status)
        found = []
        table = sl.tables(pdf)
        for page, r in with_remarks(table) if kind is bidding else table:
            got = kind(page, r, stem)
            found += got if isinstance(got, list) else [got] if got else []
        if not found:
            raise SystemExit(f'{pdf.name}: no lines read; has its table changed?')
        log(f'{stem}: {len(found)} lines')
        rows += found
    for pdf in sorted(RAW.glob('reports/*bidding*.pdf'), reverse=True)[1:]:
        rows += still_stopped(rows, [x for p, r in with_remarks(sl.tables(pdf)) for x in bidding(p, r, pdf.stem)])
    sl.write_csv(OFFICIAL, COLUMNS, rows)


def official_rows(path: Path = OFFICIAL) -> list[dict]:
    def read(r):
        return {**r, **{c: number(r[c]) for c in ('ckm', *PROGRESS)}, 'source': r['report'].split(' ')[0]}
    return il.settle([il.official_row(**read({k: v or None for k, v in r.items()})) for r in sl.read_csv(path)])


def reviewed(path: Path = REVIEWED) -> dict[int, dict]:
    return {int(r['gid']): r for r in sl.read_csv(path)}


def find(line: dict, rows: list[dict], by_hand: dict[int, dict]) -> dict | None:
    """The official row for one line: a person's choice first, then the strict match."""
    hand = by_hand.get(line['gid'])
    if hand:
        if not hand['official_name']:
            return None
        parts = []
        for start in hand['official_name'].split(PARTS):
            named = [r for r in rows if r['name'].startswith(start)]
            if not named:
                raise SystemExit(f"ists_reviewed_matches.csv, gid {line['gid']}: no official row starts {start!r}")
            parts.append(next((r for r in named if r['ckm'] is not None), named[0]))
        best = parts[0] if len(parts) == 1 else {
            **parts[0], 'name': '; '.join(r['name'] for r in parts), 'ckm': sum(r['ckm'] for r in parts)}
        fits = il.length_agrees(line['km'], best['ckm'], line['name'])
        return {'row': best, 'check': il.NAME_ONLY if fits is None else il.NAME_AND_LENGTH if fits
                else il.LENGTH_DIFFERS, 'also': [r['key'] for r in parts[1:]]}
    return il.match(line['name'], line['kv'], line['km'], line['map_status'], rows)


def read_lines(con) -> list[dict]:
    got = con.execute(f"""SELECT gid, line_name, voltage, status,
        ST_Length_Spheroid(geometry) / 1000 FROM '{ROUTES}' ORDER BY gid""").fetchall()
    return [dict(gid=int(g), name=n, kv=il.voltage(v or '') or il.voltage(n), map_status=s, km=km) for g, n, v, s, km in got]


def review() -> None:
    con, rows, by_hand = pipeline.make_con(), official_rows(), reviewed()
    lines = read_lines(con)
    tally: Counter = Counter()
    for x in lines:
        m = find(x, rows, by_hand)
        tally[x['map_status'], m['row']['status'] if m else 'no official row', m['check'] if m else ''] += 1
        if (not m or m['check'] == il.LENGTH_DIFFERS) and x['gid'] not in by_hand:
            at = il.stations(x['name'])
            near = sorted(rows, key=lambda r: il.likeness(at, r['_at']), reverse=True)[:3]
            if x['map_status'] != 'Commissioned' or m:
                print(f"{x['gid']}\t{x['map_status']}\t{x['kv']}\t{x['km']:.1f}\t{x['name'][:110]}")
                for r in ([m['row']] if m else near):
                    if m or il.likeness(at, r['_at']) >= 0.5:
                        print('\t', f"{il.likeness(at, r['_at']):.2f}", r['status'][:12], r['ckm'], r['source'], r['name'][:110])
    for k, n in sorted(tally.items()):
        print(n, *k, sep='\t')


# ── bake ─────────────────────────────────────────────────────────────────────

COMPARED = {'status_now': 'VARCHAR', 'status_from': 'VARCHAR', 'due': 'VARCHAR', 'finished': 'VARCHAR',
            'official_name': 'VARCHAR', 'official_ckm': 'DOUBLE', 'official_agency': 'VARCHAR',
            'official_report': 'VARCHAR', 'match_check': 'VARCHAR', 'route': 'VARCHAR', 'route_km': 'DOUBLE',
            'shown_as': 'VARCHAR', **{c: 'DOUBLE' if c == 'ckm_strung' else 'INTEGER' for c in PROGRESS}}
NO_ROUTE = f'{il.BUILDING}, route not published'
MAP_ONLY = 'PM GatiShakti map, March 2026 (not in the reports)'


def month_name(year_month: str) -> str:
    """'2026-11' as 'November 2026'."""
    year, n = year_month.split('-')
    return f'{calendar.month_name[int(n)]} {year}'


def report_name(stem: str) -> str:
    """'CEA bid lines finished 2026-11' as 'CEA, November 2026'."""
    return f"{stem.split(' ')[0]}, {month_name(stem.split(' ')[-1])}"


def compared(line: dict, m: dict | None) -> dict:
    """The new columns of one line: what the reports say, or the map's own status where they have no such line."""
    out = {'gid': line['gid'], 'official_id': None, 'map_status': line['map_status'], 'route_km': round(line['km'], 1)}
    if not m:
        own = {'Under Bidding': il.BIDDING, 'Under Construction': il.BUILDING}
        return {**out, 'status_now': own.get(line['map_status'], line['map_status']), 'status_from': MAP_ONLY}
    r = m['row']
    return {**out, 'official_id': r['key'], 'also': m.get('also', []), **{c: r.get(c) for c in PROGRESS},
            'status_now': r['status'], 'status_from': report_name(r['report']),
            'due': r['due_now'] or r['due_first'] if r['status'] in (il.BUILDING, il.BIDDING) else None,
            'finished': r['finished'],
            'official_name': r['name'], 'official_ckm': r['ckm'], 'official_agency': r['agency'],
            'official_report': r['report'], 'match_check': m['check']}


def as_of(rows: list[dict], word: str = '') -> str:
    """The newest month of the reports whose name has `word`."""
    return max(r['report'].split(' ')[-1] for r in rows if word in r['report'])


def straight_lines(con, rows: list[dict], drawn: set[str], path: Path = STRAIGHT) -> list[dict]:
    """The lines being built that the map lacks, from end to end. One that is finished by now, or has a route, is left out;
    one whose reported length does not fit its two ends stops the bake, because an end must be wrong."""
    at = {r['station']: (float(r['lon']), float(r['lat'])) for r in sl.read_csv(STATIONS)}
    out = []
    for r in sl.read_csv(path):
        named = [x for x in rows if x['name'] == r['official_name']]
        if not named:
            raise SystemExit(f"{path.name}: no official row is named {r['official_name']!r}")
        row = next((x for x in named if x['status'] == il.BUILDING and x['ckm']), None)
        if row is None or row['key'] in drawn:
            continue
        a, b = at[r['from_station']], at[r['to_station']]
        wkt = f'LINESTRING ({a[0]} {a[1]}, {b[0]} {b[1]})'
        km = con.execute('SELECT ST_Length_Spheroid(ST_GeomFromText(?)) / 1000', [wkt]).fetchone()[0]
        if not il.ends_agree(km, row['ckm']):
            raise SystemExit(f"{path.name}: {r['name']} is {km:.0f} km end to end but {row['ckm']} ckm in the report")
        c = compared({'gid': None, 'map_status': None, 'km': km}, {'row': row, 'check': None})
        out.append({**c, 'route': il.STRAIGHT, 'route_km': None, 'shown_as': NO_ROUTE,
                    'line_name': r['name'], 'voltage': f"{r['kv']} kV", 'wkt': wkt})
    return out


def bake() -> dict:
    con = pipeline.make_con()
    rows, by_hand = official_rows(), reviewed()
    out = [compared(x, find(x, rows, by_hand)) for x in read_lines(con)]
    il.mark_earlier_routes(out)
    for r in out:
        r['shown_as'] = r['status_now']
    drawn = {k for r in out for k in (r['official_id'], *r.get('also', []))}
    straight = straight_lines(con, rows, drawn)
    ends = WORK / 'straight.json'
    pipeline.write_json(ends, [{k: r.get(k) for k in ('line_name', 'voltage', 'wkt', *COMPARED)} for r in straight])
    flat = WORK / 'compared.json'
    pipeline.write_json(flat, [{k: r.get(k) for k in ('gid', *COMPARED)} for r in out])
    schema = ', '.join(f"{c}: '{t}'" for c, t in {'gid': 'BIGINT', **COMPARED}.items())
    con.execute(f"""CREATE TABLE lines AS SELECT l.* EXCLUDE (geometry, bbox, gid, __gid), l.gid,
        {', '.join('c.' + c for c in COMPARED)}, l.geometry
        FROM '{ROUTES}' l JOIN read_json('{flat}', format = 'array', columns = {{{schema}}}) c ON c.gid = l.gid::BIGINT""")
    named = {'line_name': 'VARCHAR', 'voltage': 'VARCHAR', 'wkt': 'VARCHAR', **COMPARED}
    extra = ', '.join(f"{c}: '{t}'" for c, t in named.items())
    con.execute(f"""INSERT INTO lines BY NAME SELECT * EXCLUDE (wkt), ST_SetCRS(ST_GeomFromText(wkt), 'OGC:CRS84') AS geometry
        FROM read_json('{ends}', format = 'array', columns = {{{extra}}})""")
    open_lines = {r['key']: r for r in rows if r['status'] == il.BUILDING and r['ckm'] and len(r['_at']) > 1}
    return sl.publish(con, 'lines', SPEC, TILE_FIELDS, {
        'pulled_at': sl.CHECKED, 'as_of': month_name(as_of(rows)), 'bids_as_of': month_name(as_of(rows, 'bidding')),
        'from_map': sum(r['official_id'] is None for r in out),
        'finished_from_map': sum(r['official_id'] is None and r['status_now'] == il.COMMISSIONED for r in out),
        'by_status': dict(Counter(r['status_now'] for r in out)),
        'straight': len(straight), 'with_towers': sum(r.get('towers_planned') is not None for r in [*out, *straight]),
        'changed': sum(r['official_id'] is not None and r['status_now'].lower() != r['map_status'].lower() for r in out),
        'in_reports': sum(r['official_id'] is not None for r in out),
        'length_checked': sum(r.get('match_check') == il.NAME_AND_LENGTH for r in out),
        'length_differs': sum(r.get('match_check') == il.LENGTH_DIFFERS for r in out),
        'earlier_routes': sum(r['route'] == il.EARLIER for r in out),
        'being_built': len(open_lines),
        'being_built_without_route': len(set(open_lines) - drawn - {r['official_id'] for r in straight})}, WORK, max_zoom=12)


# ── register ─────────────────────────────────────────────────────────────────

SPEC = pipeline.LayerSpec(
    LAYER_ID, 'New and planned transmission lines', 'lines',
    'Inter-state power lines that are out for bids, being built or lately finished, with their status '
    'checked against government reports.',
    'infrastructure', 'PM GatiShakti (Ministry of Power), CEA and CTUIL', 'CC0-1.0',
    {'name': 'Ministry of Power, on PM GatiShakti', 'url': 'https://gis.pmgatishakti.gov.in/'},
    'Planned_Transmission_Lines', 'infra/planned-transmission-lines',
    ['transmission line', 'transmission lines', 'power line', 'power grid', 'ISTS', 'TBCB', 'RTM', 'LILO', 'route survey',
     'under construction', 'under bidding', 'CTUIL', 'CEA', 'PGCIL', 'POWERGRID', '765 kV', '400 kV', 'high tension line',
     'electricity', 'GatiShakti', 'right of way', '220 kV', 'HVDC', 'tower'],
    source_url=ROUTES_URL, source_org='Ministry of Power (PM GatiShakti), Central Electricity Authority, CTUIL',
    as_built=True)
TILE_FIELDS = ['line_name', 'voltage', 'status_now', 'status_from', 'due', 'finished', 'official_agency', 'official_ckm',
               'route_km', 'route', 'match_check', 'status', *PROGRESS,
               'shown_as']
COLOURS = {'column': 'shown_as', 'label': 'Status now', 'classes': [
    {'value': il.BIDDING, 'color': '#B0479E'}, {'value': il.BUILDING, 'color': '#F28C28'},
    {'value': NO_ROUTE, 'color': '#8A6D1F'},
    {'value': il.STOPPED, 'color': '#B3261E'}, {'value': il.COMMISSIONED, 'color': '#2B6CB0'}]}


def notes(s: dict) -> str:
    n = s['by_status']
    return (f"{s['rows'] - s['straight']:,} routes from the Ministry of Power's map on PM GatiShakti, collected by ramSeraph "
            f"(DataMeet) in March 2026. We looked up every line in the {s['as_of']} monthly reports of the Central Electricity "
            f"Authority ({CEA_PAGE}) and CTUIL ({CTUIL_PAGE}), and in CTUIL's {s['bids_as_of']} bidding calendar. "
            f"{s['in_reports']:,} lines are in them, and for {s['changed']:,} the reports give a newer status than the map. "
            f"status_now has {n.get(il.BIDDING, 0):,} lines out for bids, {n.get(il.BUILDING, 0):,} being built, "
            f"{n.get(il.STOPPED, 0):,} on hold or cancelled and {n.get(il.COMMISSIONED, 0):,} finished; "
            f"status is what the map said. The other {s['from_map']:,} lines are not in "
            f"the reports we read, so they keep the map's status of March 2026, and status_from says so; the map has "
            f"{s['finished_from_map']:,} of them as finished. Many of those were built before 2000, "
            "and a few of the lines out for bids are state lines in Uttar Pradesh. "
            f"Lines were matched by the names of both ends and the voltage. For {s['length_checked']:,} the drawn length also "
            f"agrees with the reported circuit kilometres; for {s['length_differs']:,} it does not (match_check). "
            f"{s['earlier_routes']:,} routes are earlier drawings of a line that is also drawn later (route). "
            f"{s['straight']:,} more lines that CEA lists as being built have no published route. We drew each as a straight "
            "line between its two ends, which come from CTUIL's papers, PM GatiShakti and VEDAS, and only where the "
            "reported length fits "
            'that distance. The real line will not run there (route, shown_as). They are not in the counts above. '
            f"For {s['with_towers']:,} lines CEA also gives the progress: towers planned, foundations laid, towers put up and "
            'circuit kilometres of wire strung. '
            f"This is not every new line: of {s['being_built']:,} lines CEA lists as being built, "
            f"{s['being_built_without_route']:,} are not here at all. A route drawn for bidding can change when the line is "
            'surveyed. Use it to plan, not to find the exact place of a tower.')


if __name__ == '__main__':
    pipeline.run_cli(SPEC, {
        'fetch': lambda a: pipeline.download(ROUTES_URL, ROUTES), 'reports': lambda a: read_reports(),
        'review': lambda a: review(), 'bake': lambda a: bake(),
        'register': lambda a: sl.register(SPEC, notes, COLOURS, f'Reports of {month_name(as_of(official_rows()))}')}, doc=__doc__)
