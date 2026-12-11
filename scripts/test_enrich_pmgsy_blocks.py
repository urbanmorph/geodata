"""enrich_pmgsy_blocks: a rebuild from fetch.sh joins the block, district and state
names into PMGSY_Blocks.parquet, and a second run changes nothing.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_enrich_pmgsy_blocks.py -q
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import enrich_pmgsy_blocks as e  # noqa: E402
from pipeline import file_md5, make_con  # noqa: E402


def _sources(tmp_path):
    parquet, csv = tmp_path / 'PMGSY_Blocks.parquet', tmp_path / 'PMGSY_Masterdata.csv'
    csv.write_text('BLOCK_ID,BLOCK_NAME,DISTRICT_NAME,STATE_NAME\n1,Alpha,Dee,Ess\n')
    make_con().execute(f"""COPY (SELECT * FROM (VALUES (1, 10, 100, ST_Point(77, 12)), (2, 10, 100, ST_Point(78, 13)))
        t(BLOCK_ID, STATE_ID, DISTRICT_I, geometry)) TO '{parquet}' (FORMAT parquet)""")
    return parquet, csv


def test_joins_the_names_and_keeps_every_block(tmp_path):
    parquet, csv = _sources(tmp_path)
    assert e.enrich(parquet, csv) is True
    rows = make_con().execute(
        f"SELECT BLOCK_ID, DISTRICT_ID, BLOCK_NAME, DISTRICT_NAME, STATE_NAME FROM '{parquet}' ORDER BY 1").fetchall()
    assert rows == [(1, 100, 'Alpha', 'Dee', 'Ess'), (2, 100, None, None, None)]


def test_a_second_run_changes_nothing(tmp_path):
    parquet, csv = _sources(tmp_path)
    e.enrich(parquet, csv)
    before = file_md5(parquet)
    assert e.enrich(parquet, csv) is False
    assert file_md5(parquet) == before
