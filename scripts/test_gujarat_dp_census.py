"""Census 2011 village populations (PCA) for the population check: download plan, parse, cache.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_census.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import census  # noqa: E402


def test_each_2011_district_has_its_catalogue_download():
    urls = census.district_urls()
    assert len(urls) == 26
    assert urls['2411'] == 'https://censusindia.gov.in/nada/index.php/catalog/41156/download/44787'
    assert urls['2401'].endswith('/catalog/41146/download/44777')


def test_village_rows_are_read_with_their_2011_code_and_population(tmp_path):
    openpyxl = pytest.importorskip('openpyxl')
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(['State', 'District', 'DT Name', 'CD Block', 'Town/Village', 'Ward', 'EB', 'Level', 'Name', 'TRU',
               'No_HH', 'TOT_P'])
    ws.append(['24', '478', 'Porbandar ', '0101', '000000', '0000', '000000', 'CD BLOCK', 'Porbandar', 'Total', 1, 9])
    ws.append(['24', '478', 'Porbandar ', '0101', '514168', '0000', '000000', 'VILLAGE', 'Advana', 'Rural', 1234,
               5736])
    ws.append(['24', '478', 'Porbandar ', '0101', '802519', '0000', '000000', 'TOWN', 'Porbandar', 'Urban', 9, 99])
    p = tmp_path / 'pca_2411.xlsx'
    wb.save(p)
    rows = census.read_pca(p)
    assert rows == [{'code': '514168', 'name': 'Advana', 'level': 'VILLAGE', 'district': 'Porbandar',
                     'tot_p': 5736}, {'code': '802519', 'name': 'Porbandar', 'level': 'TOWN',
                                      'district': 'Porbandar', 'tot_p': 99}]


def test_fetch_skips_files_it_has(tmp_path):
    got = []
    for code in census.district_urls():
        (tmp_path / f'pca_{code}.xlsx').write_bytes(b'PK\x03\x04 cached')
    census.fetch_all(tmp_path, got.append, download=lambda url, dest: got.append(('download', url)),
                     build=lambda d: None)
    assert not [g for g in got if isinstance(g, tuple)]
