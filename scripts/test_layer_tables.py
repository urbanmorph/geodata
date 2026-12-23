"""Tests for layer_tables.py. Run: python3 -m pytest scripts/test_layer_tables.py -q -p no:cacheprovider"""
import duckdb

import pipeline
from layer_tables import Table

T = Table('crops', 'Crops', 'Each crop', 'X_Crops')


def test_writes_csv_and_parquet_in_the_same_order_and_the_same_bytes_twice(tmp_path):
    con = duckdb.connect()
    sql = "SELECT * FROM (VALUES (2, 'b', NULL), (1, 'a', 0.5)) t(n, s, v)"
    assert T.write(con, sql, 'n', tmp_path) == 2
    first = {k: pipeline.file_md5(p) for k, p in T.paths(tmp_path).items()}
    assert T.paths(tmp_path)['crops_csv'].read_text() == 'n,s,v\n1,a,0.5\n2,b,\n'
    T.write(con, sql, 'n', tmp_path)
    assert {k: pipeline.file_md5(p) for k, p in T.paths(tmp_path).items()} == first


def test_block_names_the_published_files():
    summ = {'names': {'crops_csv': 'X.1.csv', 'crops_parquet': 'X.2.parquet'},
            'sizes': {'crops_csv': 10, 'crops_parquet': 5}, 'table_rows': {'crops': 2}}
    assert T.block(summ, 'https://d/p') == {
        'id': 'crops', 'title': 'Crops', 'description': 'Each crop', 'rows': 2,
        'csv': {'url': 'https://d/p/X.1.csv', 'bytes': 10}, 'parquet': {'url': 'https://d/p/X.2.parquet', 'bytes': 5}}
