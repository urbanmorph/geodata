"""gw_quality_cgwb_2023: CGWB's well-wise groundwater quality table for 2023 (pre-monsoon, unconfined
aquifers), parsed from the published PDF. The word boxes below are real ones from `pdftotext -bbox` of the
PDF (page 1, page 93 and page 200), so the tests pin how the parser reads the actual layout: the two-line
header, a location that wraps onto a second line, and the Odisha pages whose numbers sit closer together.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_cgwb_gw_quality_2023.py -q
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_cgwb_gw_quality_2023 as g  # noqa: E402
import pipeline  # noqa: E402

# The header (both lines) exactly as pdftotext places it on every page.
HEADER = [
    (53.3, 55.3, 57.2, 'S.'), (58.2, 55.3, 64.9, 'No.'), (90.8, 55.3, 100.8, 'State'),
    (148.1, 55.3, 162.2, 'District'), (211.7, 55.3, 228.7, 'Location'), (258.4, 55.3, 277.9, 'Longitude'),
    (285.4, 55.3, 301.1, 'Latitude'), (311.5, 55.3, 320.4, 'Year'), (335.2, 55.3, 340.6, 'pH'),
    (349.7, 55.3, 355.4, 'EC'), (356.5, 55.3, 370.0, '(µS/cm'), (371.2, 55.3, 374.8, 'at'),
    (377.4, 55.3, 385.8, 'CO3'), (386.9, 55.3, 399.4, '(mg/L)'), (356.4, 60.6, 361.0, '25'),
    (362.0, 60.6, 368.1, '°C)'), (405.8, 55.3, 417.2, 'HCO3'), (405.2, 60.6, 417.8, '(mg/L)'),
    (423.8, 55.3, 428.0, 'Cl'), (429.0, 55.3, 441.5, '(mg/L)'), (445.7, 55.3, 448.2, 'F'),
    (449.3, 55.3, 461.8, '(mg/L)'), (470.8, 55.3, 478.9, 'SO4'), (468.6, 60.6, 481.1, '(mg/L)'),
    (491.8, 55.3, 500.2, 'NO3'), (489.7, 60.6, 502.2, '(mg/L)'), (513.0, 55.3, 521.2, 'PO4'),
    (510.8, 60.6, 523.4, '(mg/L)'), (530.2, 55.3, 539.9, 'Total'), (541.0, 55.3, 559.7, 'Hardness'),
    (563.4, 55.3, 568.7, 'Ca'), (569.8, 55.3, 582.3, '(mg/L)'), (584.2, 55.3, 590.1, 'Mg'),
    (591.2, 55.3, 603.8, '(mg/L)'), (605.6, 55.3, 610.9, 'Na'), (612.0, 55.3, 624.5, '(mg/L)'),
    (627.8, 55.3, 630.8, 'K'), (631.9, 55.3, 644.4, '(mg/L)'), (538.7, 60.6, 551.2, '(mg/L)'),
    (648.6, 55.3, 653.4, 'Fe'), (654.5, 55.3, 665.9, '(ppm)'), (670.2, 55.3, 675.2, 'As'),
    (676.3, 55.3, 686.6, '(ppb)'), (692.4, 55.3, 695.3, 'U'), (696.5, 55.3, 706.7, '(ppb)'),
]
TITLE = [(156.2, 20.7, 196.8, 'Ground'), (199.9, 20.7, 232.5, 'Water'), (611.8, 20.7, 630.0, '2023')]

# Page 1, serials 1 and 2 (Andaman & Nicobar Islands).
P1_ROWS = [
    (57.8, 61.2, 60.1, '1'), (67.3, 61.2, 84.3, 'Andaman'), (85.4, 61.2, 88.2, '&amp;'), (89.3, 61.2, 103.0, 'Nicobar'),
    (104.0, 61.2, 116.6, 'Islands'), (126.0, 61.2, 135.8, 'North'), (136.9, 61.2, 139.6, '&amp;'),
    (140.8, 61.2, 152.5, 'Middle'), (153.5, 61.2, 170.5, 'Andaman'), (185.9, 61.2, 202.3, 'Bakultala'),
    (260.8, 61.2, 275.5, '92.8577'), (285.4, 61.2, 300.1, '12.5043'), (311.4, 61.2, 320.5, '2023'),
    (334.2, 61.2, 342.1, '7.96'), (358.9, 61.2, 365.7, '395'), (387.5, 61.2, 389.7, '0'), (408.2, 61.2, 415.1, '171'),
    (430.6, 61.2, 435.1, '14'), (450.0, 61.2, 457.9, '0.18'), (472.8, 61.2, 477.3, '28'), (495.0, 61.2, 497.3, '8'),
    (513.4, 61.2, 521.3, '0.04'), (541.7, 61.2, 548.5, '160'), (570.7, 61.2, 575.3, '12'), (591.8, 61.2, 596.4, '32'),
    (613.0, 61.2, 617.5, '18'), (635.2, 61.2, 637.4, '5'), (653.5, 61.2, 661.4, '0.53'), (677.9, 61.2, 679.2, '-'),
    (699.0, 61.2, 700.4, '-'),
    (57.8, 67.1, 60.1, '2'), (67.3, 67.1, 84.3, 'Andaman'), (85.4, 67.1, 88.2, '&amp;'), (89.3, 67.1, 103.0, 'Nicobar'),
    (104.0, 67.1, 116.6, 'Islands'), (126.0, 67.1, 135.8, 'North'), (136.9, 67.1, 139.6, '&amp;'),
    (140.8, 67.1, 152.5, 'Middle'), (153.5, 67.1, 170.5, 'Andaman'), (185.9, 67.1, 202.1, 'Baratang'),
    (203.1, 67.1, 221.6, '(Nilambur)'), (260.8, 67.1, 275.5, '92.7670'), (285.4, 67.1, 300.1, '12.1683'),
    (311.4, 67.1, 320.5, '2023'), (334.2, 67.1, 342.1, '8.19'), (358.9, 67.1, 365.7, '473'),
    (387.5, 67.1, 389.7, '0'), (409.4, 67.1, 414.0, '31'), (430.6, 67.1, 435.1, '96'), (450.0, 67.1, 457.9, '0.00'),
    (472.8, 67.1, 477.3, '50'), (493.9, 67.1, 498.5, '10'), (513.4, 67.1, 521.3, '0.03'), (541.7, 67.1, 548.5, '135'),
    (570.7, 67.1, 575.3, '26'), (591.8, 67.1, 596.4, '17'), (613.0, 67.1, 617.5, '39'), (635.2, 67.1, 637.4, '5'),
    (653.5, 67.1, 661.4, '0.00'), (677.9, 67.1, 679.2, '-'), (699.0, 67.1, 700.4, '-'),
]

# Page 93, serials 7741 and 7742: 7741's location wraps onto a line of its own, 5.2 pt below it.
P93_ROWS = [
    (54.5, 131.7, 63.6, '7741'), (67.3, 131.7, 76.0, 'Uttar'), (77.0, 131.7, 91.9, 'Pradesh'),
    (54.5, 137.6, 63.6, '7742'), (67.3, 137.6, 76.0, 'Uttar'), (77.0, 137.6, 91.9, 'Pradesh'),
    (126.0, 131.7, 144.3, 'Balrampur'), (126.0, 137.6, 144.3, 'Balrampur'), (185.9, 131.7, 191.5, '4.2'),
    (192.6, 131.7, 198.8, 'Km'), (199.7, 131.7, 209.1, 'From'), (210.0, 131.7, 221.0, 'Rehar'),
    (222.0, 131.7, 232.4, 'Bazar'), (233.4, 131.7, 248.5, 'Towards'), (185.9, 136.9, 204.9, 'Mankapur,'),
    (205.9, 136.9, 221.6, 'Adjusent'), (222.6, 136.9, 227.4, 'To'), (228.4, 136.9, 239.4, 'Durga'),
    (240.4, 136.9, 243.3, 'Ji'), (185.9, 137.6, 199.0, 'Bakauli'), (260.8, 131.7, 275.5, '82.2606'),
    (260.8, 137.6, 275.5, '82.5645'), (285.4, 131.7, 300.1, '27.1587'), (285.4, 137.6, 300.1, '27.5330'),
    (311.4, 131.7, 320.5, '2023'), (311.4, 137.6, 320.5, '2023'), (334.2, 131.7, 342.1, '7.81'),
    (334.2, 137.6, 342.1, '7.11'), (358.9, 131.7, 365.7, '418'), (387.5, 131.7, 389.8, '0'),
    (357.8, 137.6, 366.9, '1191'), (387.5, 137.6, 389.8, '0'), (408.2, 131.7, 415.1, '244'),
    (408.2, 137.6, 415.1, '573'), (430.6, 131.7, 435.1, '14'), (430.6, 137.6, 435.1, '71'),
    (450.0, 131.7, 457.9, '0.28'), (450.0, 137.6, 457.9, '0.43'), (473.9, 131.7, 476.2, '0'),
    (472.8, 137.6, 477.4, '46'), (495.0, 131.7, 497.3, '0'), (495.0, 137.6, 497.3, '0'), (513.4, 131.7, 521.3, '0.00'),
    (513.4, 137.6, 521.3, '0.00'), (541.7, 131.7, 548.5, '190'), (570.7, 131.7, 575.3, '58'),
    (591.8, 131.7, 596.4, '11'), (613.0, 131.7, 617.5, '14'), (635.2, 131.7, 637.4, '3'), (541.7, 137.6, 548.5, '510'),
    (570.7, 137.6, 575.3, '80'), (591.8, 137.6, 596.4, '74'), (613.0, 137.6, 617.5, '55'), (635.2, 137.6, 637.4, '4'),
    (653.5, 131.7, 661.4, '0.30'), (653.5, 137.6, 661.4, '0.00'), (674.6, 131.7, 682.6, '0.00'),
    (674.6, 137.6, 682.6, '0.00'), (695.8, 131.7, 703.7, '6.18'), (694.6, 137.6, 704.8, '10.89'),
]

# Page 200, serial 16717 (Odisha): only Fe, As and U measured, the columns set closer together.
P200_ROW = [
    (53.3, 61.2, 64.7, '16717'), (67.3, 61.2, 80.0, 'Odisha'), (126.0, 61.2, 151.5, 'SAMBALPUR'),
    (185.9, 61.2, 199.5, 'Hatibari'), (200.5, 61.2, 202.8, '1'), (263.0, 61.2, 280.1, '83.89722'),
    (286.4, 61.2, 303.5, '21.53056'), (317.5, 61.2, 326.6, '2023'), (337.4, 61.2, 338.8, '-'),
    (361.7, 61.2, 363.0, '-'), (388.0, 61.2, 389.3, '-'), (411.0, 61.2, 412.4, '-'), (432.1, 61.2, 433.5, '-'),
    (453.2, 61.2, 454.6, '-'), (474.4, 61.2, 475.7, '-'), (495.5, 61.2, 496.8, '-'), (516.6, 61.2, 518.0, '-'),
    (544.4, 61.2, 545.8, '-'), (572.3, 61.2, 573.7, '-'), (593.4, 61.2, 594.8, '-'), (614.5, 61.2, 615.9, '-'),
    (635.6, 61.2, 637.0, '-'), (656.9, 61.2, 667.1, '0.012'), (673.4, 61.2, 683.6, '1.052'),
    (694.6, 61.2, 704.8, '0.227'),
]


def bbox_html(*pages) -> str:
    """A `pdftotext -bbox` document holding these words, one <page> per list."""
    body = ''.join('<page width="612" height="792">' + ''.join(
        f'<word xMin="{x0}" yMin="{y0}" xMax="{x1}" yMax="{y0 + 4}">{t}</word>' for x0, y0, x1, t in words)
        + '</page>' for words in pages)
    return f'<html><body><doc>{body}</doc></body></html>'


def parse(*words, page=1):
    return g.parse_page(g.read_bbox(bbox_html(list(words)))[0], page)


# ── reading the page ─────────────────────────────────────────────────────────

def test_the_columns_are_named_as_printed_with_both_header_lines():
    assert g.COLUMNS == [
        'S. No.', 'State', 'District', 'Location', 'Longitude', 'Latitude', 'Year', 'pH', 'EC (µS/cm at 25 °C)',
        'CO3 (mg/L)', 'HCO3 (mg/L)', 'Cl (mg/L)', 'F (mg/L)', 'SO4 (mg/L)', 'NO3 (mg/L)', 'PO4 (mg/L)',
        'Total Hardness (mg/L)', 'Ca (mg/L)', 'Mg (mg/L)', 'Na (mg/L)', 'K (mg/L)', 'Fe (ppm)', 'As (ppb)',
        'U (ppb)']


def test_a_row_reads_every_cell_as_printed_and_skips_title_and_header():
    rows, problems, notes = parse(*TITLE, *HEADER, *P1_ROWS)
    assert problems == [] and notes == []
    assert [r['S. No.'] for r in rows] == ['1', '2']
    first = rows[0]
    assert first['State'] == 'Andaman & Nicobar Islands' and first['District'] == 'North & Middle Andaman'
    assert first['Location'] == 'Bakultala' and rows[1]['Location'] == 'Baratang (Nilambur)'
    assert (first['Longitude'], first['Latitude'], first['Year']) == ('92.8577', '12.5043', '2023')
    assert [first[c] for c in g.COLUMNS[7:]] == ['7.96', '395', '0', '171', '14', '0.18', '28', '8', '0.04', '160',
                                                 '12', '32', '18', '5', '0.53', '-', '-']
    assert first['pdf_page'] == 1


def test_a_location_that_wraps_takes_its_second_line_and_the_next_row_stays_whole():
    rows, problems, _ = parse(*HEADER, *P93_ROWS, page=93)
    assert problems == []
    assert [(r['S. No.'], r['Location']) for r in rows] == [
        ('7741', '4.2 Km From Rehar Bazar Towards Mankapur, Adjusent To Durga Ji'), ('7742', 'Bakauli')]
    assert rows[0]['U (ppb)'] == '6.18' and rows[1]['U (ppb)'] == '10.89'
    assert rows[1]['EC (µS/cm at 25 °C)'] == '1191'


def test_the_closer_set_odisha_columns_land_in_their_own_cells():
    rows, problems, _ = parse(*HEADER, *P200_ROW, page=200)
    assert problems == []
    r = rows[0]
    assert (r['Location'], r['Longitude'], r['Latitude'], r['Year']) == ('Hatibari 1', '83.89722', '21.53056', '2023')
    assert (r['pH'], r['K (mg/L)'], r['Fe (ppm)'], r['As (ppb)'], r['U (ppb)']) == ('-', '-', '0.012', '1.052', '0.227')


def test_a_page_whose_header_moved_is_refused():
    moved = [(x0 + 30, y, x1 + 30, t) if t == 'Location' else (x0, y, x1, t) for x0, y, x1, t in HEADER]
    with pytest.raises(ValueError, match='header'):
        parse(*moved, *P1_ROWS)


def test_a_wrapped_district_joins_its_row_too():
    # page 102: "Maunath Bhanjan" wraps in the District cell of serial 8503 and is whole for 8505
    words = [
        (54.5, 167.0, 63.6, '8503'), (67.3, 167.0, 76.0, 'Uttar'), (77.0, 167.0, 91.9, 'Pradesh'),
        (126.0, 167.0, 141.7, 'Maunath'), (126.0, 172.2, 140.8, 'Bhanjan'), (185.9, 167.0, 210.8, 'Hanumanganj'),
        (54.5, 172.9, 63.6, '8505'), (67.3, 172.9, 76.0, 'Uttar'), (77.0, 172.9, 91.9, 'Pradesh'),
        (126.0, 172.9, 141.7, 'Maunath'), (142.8, 172.9, 157.6, 'Bhanjan'), (185.9, 172.9, 195.7, 'Block'),
        (196.8, 172.9, 207.5, 'Office')]
    numbers = [(x0, y, x1, t) for x0, _, x1, t in P1_ROWS if x0 > 256 and _ == 61.2 for y in (167.0, 172.9)]
    rows, problems, _ = parse(*HEADER, *words, *numbers, page=102)
    assert problems == []
    assert [(r['District'], r['Location']) for r in rows] == [
        ('Maunath Bhanjan', 'Hanumanganj'), ('Maunath Bhanjan', 'Block Office')]


def test_blank_cells_and_degree_minute_second_coordinates_are_noted_as_printed():
    no_ph = [w for w in P1_ROWS if not (w[1] == 61.2 and w[3] == '7.96')]
    # page 125, serial 10455 (Udupi) prints degrees minutes seconds
    dms = [(260.0, 67.1, 265.0, '74'), (266.0, 67.1, 270.0, '41'), (271.0, 67.1, 275.5, '25')]
    two = [w for w in no_ph if not (w[1] == 67.1 and w[3] == '92.7670')] + dms
    rows, problems, notes = parse(*HEADER, *two)
    assert problems == []
    assert rows[0]['pH'] == '' and rows[1]['Longitude'] == '74 41 25'
    assert notes == ['page 1 serial 1: pH is blank', "page 1 serial 2: Longitude is '74 41 25'"]


def test_words_far_apart_in_one_cell_or_a_stray_line_are_problems_not_guesses():
    apart = [(304.5, 61.2, 306.5, '9')]           # a stray mark left of the Year cell
    stray = (300.0, 90.0, 310.0, 'stray')
    rows, problems, _ = parse(*HEADER, *P1_ROWS, *apart, stray)
    assert [r['S. No.'] for r in rows] == ['1', '2']
    assert any('serial 1: Year holds words from apart' in p for p in problems)
    assert any('stray' in p for p in problems)


# ── checking the whole table ─────────────────────────────────────────────────

def test_serial_check_lists_gaps_and_duplicates_exactly():
    rows = [{'S. No.': s} for s in ('1', '2', '2', '4', '5')]
    assert g.check_serials(rows) == {'rows': 5, 'first': 1, 'last': 5, 'gaps': [3], 'duplicates': [2]}


def test_a_contiguous_table_has_no_gaps():
    assert g.check_serials([{'S. No.': str(i)} for i in range(1, 11)]) == {
        'rows': 10, 'first': 1, 'last': 10, 'gaps': [], 'duplicates': []}


# ── pull: the PDF fetched once, pinned by md5 ────────────────────────────────

def test_the_pull_fetches_the_pdf_once_and_pins_its_md5(tmp_path):
    body = b'%PDF-1.4 test'
    got = []

    def download(url, dest):
        got.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
    first = g.pull(tmp_path, download, now='2026-12-12T10:00:00+00:00')
    assert got == [g.PDF_URL]
    assert first == {'url': g.PDF_URL, 'md5': hashlib.md5(body).hexdigest(), 'bytes': len(body),
                     'path': str(tmp_path / 'source' / g.PDF_NAME), 'pulled_at': '2026-12-12T10:00:00+00:00'}
    assert g.pull(tmp_path, download, now='2026-12-13T10:00:00+00:00') == first and got == [g.PDF_URL]


def test_a_moved_work_folder_does_not_re_date_the_pull(tmp_path):
    """Only the PDF's md5 dates the pull (owner, 12 Dec): the cache copied to another folder keeps pulled_at."""
    def download(url, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b'%PDF-1.4 test')
    first = g.pull(tmp_path / 'a', download, now='2026-12-12T10:00:00+00:00')
    import shutil
    shutil.copytree(tmp_path / 'a', tmp_path / 'b')
    moved = g.pull(tmp_path / 'b', download, now='2026-12-14T10:00:00+00:00')
    assert moved['pulled_at'] == first['pulled_at'] and moved['path'] == str(tmp_path / 'b' / 'source' / g.PDF_NAME)


def test_the_pdf_mirrors_under_the_layer_s_source_prefix(tmp_path):
    pdf = tmp_path / g.PDF_NAME
    pdf.write_bytes(b'%PDF-1.4 test')
    put = []
    keys = g.upload_sources(pdf, s3='s3', put=lambda s3, path, key: put.append(key))
    assert keys == put == [f'water/gw-quality-cgwb-2023/source/final_nhs-wq_pre_2023_compressed.'
                           f'{hashlib.md5(b"%PDF-1.4 test").hexdigest()[:8]}.pdf']


def test_a_download_that_is_not_a_pdf_is_refused(tmp_path):
    def download(url, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b'<html>moved</html>')
    with pytest.raises(ValueError, match='PDF'):
        g.pull(tmp_path, download)


# ── bake: numbers as numbers where every value is one, "-" as empty ──────────

def places():
    import location_fix
    from shapely.geometry import box
    return location_fix.Places([('ANDAMAN & NICOBAR', box(92, 6, 94, 14)), ('ODISHA', box(81, 17, 88, 23)),
                                ('KARNATAKA', box(74, 11, 78.6, 18.5))])


def test_the_table_keeps_columns_in_order_and_types_only_all_number_columns(tmp_path):
    rows = parse(*HEADER, *P1_ROWS)[0] + parse(*HEADER, *P200_ROW, page=200)[0]
    rows[1]['As (ppb)'] = 'BDL'
    rows[2]['Location'] = ''
    out = tmp_path / 't.parquet'
    assert g.build_table(pipeline.make_con(), rows, out, places())['counts']['ok'] == 3
    con = pipeline.make_con()
    cols = {r[0]: r[1] for r in con.execute(f"DESCRIBE SELECT * FROM '{out}'").fetchall()}
    assert list(cols) == [*g.COLUMNS, 'pdf_page', 'location_check', 'geometry']
    assert cols['S. No.'] == 'BIGINT' and cols['pH'] == 'DOUBLE' and cols['Location'] == 'VARCHAR'
    assert cols['As (ppb)'] == 'VARCHAR' and cols['U (ppb)'] == 'DOUBLE'
    got = con.execute(f"""SELECT "S. No.", pH, "As (ppb)", "U (ppb)", ST_X(geometry), ST_Y(geometry)
                          FROM '{out}' ORDER BY 1""").fetchall()
    assert got == [(1, 7.96, '-', None, 92.8577, 12.5043), (2, 8.19, 'BDL', None, 92.767, 12.1683),
                   (16717, None, '1.052', 0.227, 83.89722, 21.53056)]
    assert con.execute(f"""SELECT Location FROM '{out}' WHERE "S. No." = 16717""").fetchall() == [(None,)]


def test_published_coordinates_stay_and_the_point_is_the_checked_one(tmp_path):
    """Degrees-minutes-seconds text (two Udupi wells) is read when it lands in the stated state; a swap too."""
    rows = parse(*HEADER, *P1_ROWS)[0] + parse(*HEADER, *P200_ROW, page=200)[0]
    rows[0].update(State='Karnataka', District='Udupi', Longitude='74 41 25', Latitude='13 03 03')
    rows[1]['Latitude'] = ''
    rows[2]['Longitude'], rows[2]['Latitude'] = '21.53056', '83.89722'
    out = tmp_path / 't.parquet'
    s = g.build_table(pipeline.make_con(), rows, out, places())
    assert (s['counts']['fixed_dms'], s['counts']['no_point'], s['counts']['fixed_swap']) == (1, 1, 1)
    got = pipeline.make_con().execute(f"""SELECT Longitude, Latitude, location_check, round(ST_X(geometry), 5),
                                                 round(ST_Y(geometry), 5) FROM '{out}'""").fetchall()
    assert got == [('74 41 25', '13 03 03', 'fixed_dms', 74.69028, 13.05083), ('92.7670', None, 'no_point', None, None),
                   ('21.53056', '83.89722', 'fixed_swap', 83.89722, 21.53056)]


# ── register ─────────────────────────────────────────────────────────────────

PULL = {'url': g.PDF_URL, 'md5': 'b79e3dad9c62ef19bdc15858571077b9', 'bytes': 1650165, 'path': 'x',
        'pulled_at': '2026-12-12T10:00:00+00:00'}
NAMES = {f: f'CGWB_GW_Quality_2023.0123abcd.{e}' for f, e in g.EXT.items()}


def summary():
    import location_fix
    loc = {'counts': {**{v: 0 for v in location_fix.VALUES}, 'ok': 16647, 'fixed_swap': 32, 'fixed_x10': 4,
                      'fixed_dms': 1, 'outside_state': 57, 'outside_india': 11, 'no_point': 8, 'ok_coast': 16},
           'fixed': 37, 'fixed_in_stated_district': 27, 'outside_state_pairs': {}}
    return {'rows': 16776, 'states': {'Rajasthan': 1}, 'location': loc,
            'sizes': {f: 100 for f in g.EXT}, 'names': NAMES, 'pull': PULL}


def test_the_entry_is_cc_by_credited_to_cgwb_and_says_what_it_is():
    e = g.catalog_entry(summary(), {}, 'https://r2')
    assert e['id'] == 'gw_quality_cgwb_2023' and e['rows'] == 16776 and e['licence'] == 'CC-BY-4.0'
    assert e['attribution']['primary'] == {'name': 'Central Ground Water Board (CGWB)', 'url': g.SOURCE_PAGE}
    assert e['parquet'] == {
        'url': 'https://r2/water/gw-quality-cgwb-2023/CGWB_GW_Quality_2023.0123abcd.parquet', 'bytes': 100}
    assert e['category'] == 'water' and e['fetched_at'] == PULL['pulled_at']
    # an http check fingerprints the PDF's headers, never its md5: none is recorded, so the first check goes by
    # the PDF's Last-Modified (Feb 2025, before the pull) and records them (issue #304, 15 Dec 2026)
    assert e['source_check']['method'] == 'http' and e['source_check']['fingerprint'] is None
    assert e['refresh']['class'] == 'frozen'
    assert 'non_commercial' not in e
    for text in (e['notes'], g.description()):
        assert '—' not in text and 'catalog' not in text.lower()
    assert 'pre-monsoon 2023' in g.description() and 'Bhuvan groundwater quality' in g.description()
    assert 'gw_quality_premonsoon' in e['notes']
    assert '16,776 rows, one for each serial number 1 to 16,776' in e['notes']
    assert 'fixed_swap 32' in e['notes'] and 'no_point 8' in e['notes'] and 'keep the published values' in e['notes']
    assert 'location_check' in g.TILE_FIELDS
    for tag in ('fluoride', 'arsenic', 'uranium', 'nitrate', 'groundwater quality 2023'):
        assert tag in e['tags']


def test_registering_twice_changes_nothing(tmp_path):
    cat, man, sm = tmp_path / 'catalog.json', tmp_path / 'manifest.json', tmp_path / 'summary.json'
    cat.write_text(json.dumps({'layers': [], 'level_meta': {}, 'level_order': [], 'attribution': {}}))
    man.write_text('[]')
    sm.write_text(json.dumps(summary()))
    g.register(cat, man, sm, 'https://r2')
    once = cat.read_text(), man.read_text()
    g.register(cat, man, sm, 'https://r2')
    assert (cat.read_text(), man.read_text()) == once
    assert [x['id'] for x in json.loads(once[0])['layers']] == ['gw_quality_cgwb_2023']


def test_populate_scripts_agree_with_the_bake():
    import populate_refresh
    import populate_source_check
    e = g.catalog_entry(summary(), {}, 'https://r2')
    assert populate_refresh.infer(e)[0]['class'] == e['refresh']['class']
    assert populate_source_check.merge(e['source_check'], populate_source_check.infer(e, None)) == e['source_check']
